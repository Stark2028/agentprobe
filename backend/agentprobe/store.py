import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import (
    JSON, Boolean, Column, Float, ForeignKey, Index, Integer, MetaData, String, Table,
    and_, create_engine, event, insert, or_, select, update,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from .benchmark_suite import core_suite, demo_suite
from .contracts import Agent, Dataset, RunRequest
from .dsl import EVALUATOR_VERSION, compile_case
from .fixtures import AGENTS
from .runner import execution_id
from .util import digest, redact, utc

GLOBAL = "*"
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "PARTIAL"}
metadata = MetaData()
agents = Table(
    "agents", metadata, Column("owner", String(64), primary_key=True),
    Column("id", String(64), primary_key=True), Column("body", JSON, nullable=False),
)
datasets = Table(
    "dataset_versions", metadata, Column("owner", String(64), primary_key=True),
    Column("id", String(64), primary_key=True), Column("hash", String(64), primary_key=True),
    Column("created", String(40), nullable=False), Column("body", JSON, nullable=False),
)
runs = Table(
    "evaluation_runs", metadata, Column("id", String(32), primary_key=True),
    Column("owner", String(64), nullable=False), Column("status", String(12), nullable=False),
    Column("created", String(40), nullable=False), Column("finished", String(40)),
    Column("deadline", Float, nullable=False), Column("lease_until", Float),
    Column("lease", String(32)), Column("cancel", Boolean, nullable=False, default=False),
    Column("claim_count", Integer, nullable=False, default=0),
    Column("agent", JSON, nullable=False), Column("dataset_hash", String(64), nullable=False),
    Column("dataset", JSON, nullable=False), Column("config", JSON, nullable=False),
    Column("evaluator_version", String(20), nullable=False), Column("message", String(200)),
    Index("ix_runs_owner_created", "owner", "created"), Index("ix_runs_queue", "status", "lease_until", "created"),
)
executions = Table(
    "case_executions", metadata, Column("id", String(32), primary_key=True),
    Column("run_id", ForeignKey("evaluation_runs.id", ondelete="CASCADE"), nullable=False),
    Column("case_id", String(64), nullable=False), Column("trial", Integer, nullable=False),
    Column("ordinal", Integer, nullable=False), Column("status", String(16), nullable=False),
    Column("trace_id", String(32), unique=True), Column("body", JSON),
    Index("ix_executions_run_order", "run_id", "ordinal"),
)
comparisons = Table(
    "comparisons", metadata, Column("id", String(32), primary_key=True),
    Column("owner", String(64), nullable=False), Column("body", JSON, nullable=False),
)


def database_url():
    return os.getenv("AGENTPROBE_DATABASE_URL", "sqlite:///.agentprobe/agentprobe.db")


class Store:
    def __init__(self, url=None):
        parsed = make_url(url or database_url())
        if parsed.get_backend_name() == "sqlite" and parsed.database and parsed.database != ":memory:":
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(parsed, pool_pre_ping=True)
        if parsed.get_backend_name() == "sqlite":
            event.listen(self.engine, "connect", self._sqlite)

    @staticmethod
    def _sqlite(dbapi_connection, _):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
        dbapi_connection.execute("PRAGMA busy_timeout=5000")

    def initialize(self):
        if self.engine.dialect.name == "sqlite":
            with self.engine.connect() as conn:
                conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        metadata.create_all(self.engine)

    def ready(self):
        with self.engine.connect() as conn:
            conn.execute(select(runs.c.id).limit(1))

    def seed(self):
        for agent in AGENTS:
            self._insert_once(agents, owner=GLOBAL, id=agent.id, body=agent.model_dump())
        for dataset in (core_suite(), demo_suite()):
            self.add_dataset(GLOBAL, dataset)

    def _insert_once(self, table, **values):
        try:
            with self.engine.begin() as conn:
                conn.execute(insert(table).values(**values))
            return True
        except IntegrityError:
            return False

    def add_agent(self, owner, agent: Agent):
        if agent.id in {item.id for item in AGENTS} or not self._insert_once(
            agents, owner=owner, id=agent.id, body=redact(agent.model_dump())
        ):
            raise ValueError("Agent ID already exists. Register a new ID for a new version.")
        return redact(agent.model_dump())

    def agent(self, owner, agent_id):
        with self.engine.connect() as conn:
            body = conn.scalar(select(agents.c.body).where(agents.c.owner.in_([owner, GLOBAL]),
                                                          agents.c.id == agent_id))
        if body is None:
            raise KeyError("Agent was not found.")
        return Agent.model_validate(body)

    def list_agents(self, owner):
        with self.engine.connect() as conn:
            return list(conn.scalars(select(agents.c.body).where(
                agents.c.owner.in_([owner, GLOBAL])).order_by(agents.c.id)).all())

    def delete_agent(self, owner, agent_id):
        with self.engine.begin() as conn:
            changed = conn.execute(agents.delete().where(agents.c.owner == owner, agents.c.id == agent_id))
            if not changed.rowcount:
                raise KeyError("Registered agent was not found.")

    def add_dataset(self, owner, dataset: Dataset):
        if owner != GLOBAL and dataset.id in {core_suite().id, demo_suite().id}:
            raise ValueError("Built-in dataset IDs are reserved.")
        for case in dataset.cases:
            compile_case(case)
        body = redact(dataset.model_dump(mode="json"))
        verified = Dataset.model_validate(body)
        for case in verified.cases:
            compile_case(case)
        version = digest(body)
        self._insert_once(datasets, owner=owner, id=dataset.id, hash=version, created=utc(), body=body)
        return {"hash": version, **body}

    def dataset(self, owner, dataset_id, version=None):
        stmt = select(datasets).where(datasets.c.owner.in_([owner, GLOBAL]), datasets.c.id == dataset_id)
        if version:
            stmt = stmt.where(datasets.c.hash == version)
        with self.engine.connect() as conn:
            row = conn.execute(stmt.order_by(datasets.c.created.desc(), datasets.c.hash).limit(1)).mappings().first()
        if row is None:
            raise KeyError("Dataset version was not found.")
        return row["hash"], Dataset.model_validate(row["body"])

    def list_datasets(self, owner):
        with self.engine.connect() as conn:
            rows = conn.execute(select(datasets).where(datasets.c.owner.in_([owner, GLOBAL])).order_by(
                datasets.c.id, datasets.c.created.desc(), datasets.c.hash)).mappings().all()
        latest = {}
        for row in rows:
            info = latest.setdefault(row["id"], {
                "id": row["id"], "name": row["body"]["name"], "case_count": len(row["body"]["cases"]),
                "hash": row["hash"], "versions": [], "built_in": row["owner"] == GLOBAL,
            })
            info["versions"].append(row["hash"])
        return list(latest.values())

    def enqueue(self, owner, config: RunRequest):
        agent = self.agent(owner, config.agent_id)
        version, dataset = self.dataset(owner, config.dataset_id, config.dataset_version)
        known = {case.id for case in dataset.cases}
        if set(config.case_ids) - known:
            raise ValueError("Case selection contains unknown IDs.")
        selected = [case for case in dataset.cases if not config.case_ids or case.id in config.case_ids]
        if len(selected) * config.trials > 500:
            raise ValueError("The run exceeds the 500-execution limit.")
        if agent.kind != "fixture" and (config.fault_mode == "override" or
                                        config.fault_mode == "dataset" and any(c.faults for c in selected)):
            raise ValueError("Fault injection is available only for synthetic fixtures.")
        run_id = uuid4().hex
        with self.engine.begin() as conn:
            conn.execute(insert(runs).values(
                id=run_id, owner=owner, status="QUEUED", created=utc(), deadline=time.time() + config.deadline_seconds,
                agent=agent.model_dump(mode="json"), dataset_hash=version, dataset=dataset.model_dump(mode="json"),
                config=config.model_dump(mode="json"), evaluator_version=EVALUATOR_VERSION,
            ))
            entries = []
            for case in selected:
                for trial in range(1, config.trials + 1):
                    entries.append({"id": execution_id(run_id, case.id, trial), "run_id": run_id,
                                    "case_id": case.id, "trial": trial, "ordinal": len(entries), "status": "QUEUED"})
            conn.execute(insert(executions), entries)
        return self.get_run(owner, run_id, detail=False)

    def get_run(self, owner, run_id, detail=True):
        with self.engine.connect() as conn:
            row = conn.execute(select(runs).where(runs.c.id == run_id, runs.c.owner == owner)).mappings().first()
            if row is None:
                raise KeyError("Run was not found.")
            columns = [executions.c.id, executions.c.case_id, executions.c.trial, executions.c.status,
                       executions.c.trace_id]
            if detail:
                columns.append(executions.c.body)
            tasks = [dict(e) for e in conn.execute(
                select(*columns).where(executions.c.run_id == run_id).order_by(executions.c.ordinal)
            ).mappings()]
        public = {key: row[key] for key in (
            "id", "status", "created", "finished", "agent", "dataset_hash", "config", "evaluator_version", "message",
        )}
        return {**public, "dataset_name": row["dataset"]["name"], "cases": tasks,
                "progress": {"resolved": sum(e["status"] not in {"QUEUED", "RUNNING"} for e in tasks),
                             "total": len(tasks)}}

    def list_runs(self, owner, limit=30):
        columns = [runs.c.id, runs.c.status, runs.c.agent, runs.c.config, runs.c.created,
                   runs.c.finished, runs.c.dataset_hash, runs.c.message]
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(select(*columns).where(runs.c.owner == owner).order_by(
                runs.c.created.desc(), runs.c.id.desc()).limit(limit)).mappings()]

    def cancel(self, owner, run_id):
        with self.engine.begin() as conn:
            row = conn.execute(update(runs).where(
                runs.c.id == run_id, runs.c.owner == owner, runs.c.status.in_(["QUEUED", "RUNNING"]),
            ).values(cancel=True))
            if not row.rowcount:
                raise KeyError("Active run was not found.")
        return self.get_run(owner, run_id, detail=False)

    def claim(self, lease_seconds):
        now = time.time()
        available = or_(runs.c.status == "QUEUED",
                        and_(runs.c.status == "RUNNING", runs.c.lease_until < now))
        with self.engine.begin() as conn:
            ids = conn.scalars(select(runs.c.id).where(available).order_by(runs.c.created).limit(8)).all()
            for run_id in ids:
                row = conn.execute(update(runs).where(runs.c.id == run_id, available).values(
                    status="RUNNING", lease=uuid4().hex, lease_until=now + lease_seconds,
                    claim_count=runs.c.claim_count + 1,
                ).returning(*runs.c)).mappings().first()
                if row:
                    return dict(row)
        return None

    def _owned(self, conn, job, **values):
        return conn.execute(update(runs).where(
            runs.c.id == job["id"], runs.c.lease == job["lease"], runs.c.status == "RUNNING",
            runs.c.lease_until > time.time(),
        ).values(**values).returning(runs.c.cancel)).first()

    def heartbeat(self, job, lease_seconds):
        with self.engine.begin() as conn:
            return self._owned(conn, job, lease_until=time.time() + lease_seconds)

    def work_items(self, job):
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(select(executions).where(
                executions.c.run_id == job["id"], executions.c.status.in_(["QUEUED", "RUNNING"]),
            ).order_by(executions.c.ordinal)).mappings()]

    def mark_running(self, job, item):
        with self.engine.begin() as conn:
            guard = self._owned(conn, job, lease=job["lease"])
            if guard is None or guard[0]:
                return False
            conn.execute(update(executions).where(
                executions.c.id == item["id"], executions.c.status.in_(["QUEUED", "RUNNING"]),
            ).values(status="RUNNING"))
            return True

    def save(self, job, result):
        with self.engine.begin() as conn:
            if self._owned(conn, job, lease=job["lease"]) is None:
                return False
            changed = conn.execute(update(executions).where(
                executions.c.id == result["id"], executions.c.status == "RUNNING",
            ).values(status=result["verdict"], trace_id=result["trace_id"], body=result))
            return bool(changed.rowcount)

    def finish(self, job, status, message=None):
        with self.engine.begin() as conn:
            guard = self._owned(conn, job, lease=job["lease"])
            if guard is None:
                return
            if guard[0]:
                status, message = "CANCELLED", "Cancelled by request."
            conn.execute(update(runs).where(runs.c.id == job["id"]).values(
                status=status, finished=utc(), message=message, lease=None, lease_until=None,
            ))
            conn.execute(update(executions).where(
                executions.c.run_id == job["id"], executions.c.status.in_(["QUEUED", "RUNNING"]),
            ).values(status="SKIPPED"))

    def trace(self, owner, trace_id):
        with self.engine.connect() as conn:
            row = conn.execute(select(executions.c.body).join(runs).where(
                runs.c.owner == owner, executions.c.trace_id == trace_id,
            )).first()
        if row is None or row[0] is None:
            raise KeyError("Trace was not found.")
        return row[0]

    def delete_trace(self, owner, trace_id):
        with self.engine.begin() as conn:
            row = conn.execute(select(executions.c.id, executions.c.body).join(runs).where(
                runs.c.owner == owner, executions.c.trace_id == trace_id,
            )).first()
            if row is None:
                raise KeyError("Trace was not found.")
            self._clear_trace(conn, row)

    @staticmethod
    def _clear_trace(conn, row):
        body = row.body
        body["events"] = []
        for assertion in body["assertions"]:
            assertion["span_ids"] = []
        body["trace_id"] = None
        observation = body["observation"]
        body["observation"] = {key: value for key, value in observation.items()
                               if key in {"error", "tokens", "token_source", "cost"}}
        body["observation"]["state"] = {"task": {"completed": observation["state"].get("task", {}).get("completed")}}
        conn.execute(update(executions).where(executions.c.id == row.id).values(trace_id=None, body=body))

    def expire_traces(self, retention_days):
        cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat(timespec="milliseconds")
        with self.engine.begin() as conn:
            rows = conn.execute(select(executions.c.id, executions.c.body).join(runs).where(
                runs.c.finished < cutoff, executions.c.trace_id.is_not(None),
            ).limit(250)).all()
            for row in rows:
                self._clear_trace(conn, row)
        return len(rows)

    def add_comparison(self, owner, report):
        result = {"id": uuid4().hex, **report}
        self._insert_once(comparisons, id=result["id"], owner=owner, body=result)
        return result

    def comparison(self, owner, comparison_id):
        with self.engine.connect() as conn:
            body = conn.scalar(select(comparisons.c.body).where(
                comparisons.c.id == comparison_id, comparisons.c.owner == owner,
            ))
        if body is None:
            raise KeyError("Comparison was not found.")
        return body
