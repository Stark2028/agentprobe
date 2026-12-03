import argparse
import asyncio
import logging
import os
import time

from .adapters import execute_target
from .contracts import Agent, Dataset, RunRequest
from .dsl import EVALUATOR_VERSION
from .runner import execute_case
from .store import Store
from .telemetry import export_case

LEASE_SECONDS = 8
POLL_SECONDS = 0.20
logger = logging.getLogger(__name__)


async def work_once(store: Store, executor=execute_target):
    job = store.claim(LEASE_SECONDS)
    if job is None:
        return False
    config = RunRequest.model_validate(job["config"])
    agent = Agent.model_validate(job["agent"])
    cases = {case.id: case for case in Dataset.model_validate(job["dataset"]).cases}
    items = store.work_items(job)
    if job["cancel"]:
        store.finish(job, "CANCELLED")
        return True
    if job["evaluator_version"] != EVALUATOR_VERSION:
        store.finish(job, "PARTIAL", "The worker does not support this run's evaluator version.")
        return True
    if agent.kind != "fixture" and any(item["status"] == "RUNNING" for item in items):
        store.finish(job, "PARTIAL", "An interrupted external call may have committed. Investigate target state.")
        return True

    async def run_item(item):
        if not store.mark_running(job, item):
            return
        start = time.time_ns()
        result = await execute_case(job["id"], agent, cases[item["case_id"]], config, item["trial"], executor)
        if store.save(job, result):
            try:
                export_case(result, start, time.time_ns())
            except Exception as exc:
                logger.warning("Optional telemetry export failed (%s)", type(exc).__name__)

    pending = iter(items)
    running = set()
    try:
        while True:
            current = store.heartbeat(job, LEASE_SECONDS)
            if current is None:
                break
            if current[0] or time.time() >= job["deadline"]:
                if current[0]:
                    state, message = "CANCELLED", "Cancelled by request."
                else:
                    state, message = "PARTIAL", "Overall execution deadline elapsed."
                store.finish(job, state, message)
                break
            while len(running) < config.concurrency and (item := next(pending, None)) is not None:
                running.add(asyncio.create_task(run_item(item)))
            if not running:
                store.finish(job, "COMPLETED")
                break
            done, running = await asyncio.wait(running, timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
    except Exception as exc:
        logger.warning("Worker failed (%s)", type(exc).__name__)
        store.finish(job, "FAILED", "An internal worker error interrupted execution.")
    finally:
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
    return True


async def run_forever(store, once=False):
    retention = int(os.getenv("AGENTPROBE_TRACE_RETENTION_DAYS", "0"))
    if not 0 <= retention <= 3650:
        raise ValueError("Trace retention must be zero or between 1 and 3650 days.")
    next_retention = 0.0
    while True:
        try:
            now = time.monotonic()
            if retention and now >= next_retention:
                next_retention = now + 300
                store.expire_traces(retention)
            handled = await work_once(store)
        except Exception as exc:
            logger.warning("Worker polling failed (%s)", type(exc).__name__)
            if once:
                raise
            handled = False
        if once:
            return
        if not handled:
            await asyncio.sleep(POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description="Run the AgentProbe database worker.")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    store = Store()
    store.ready()
    try:
        asyncio.run(run_forever(store, args.once))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
