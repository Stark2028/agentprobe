# Architecture

AgentProbe is a modular monolith with a separately started worker. The API validates and snapshots configuration, then records a QUEUED run and one row per case and trial in a single transaction. The worker claims a run with a guarded update, monitors its lease and deadlines, and writes each result under its fencing token.

```mermaid
erDiagram
    AGENTS {
      string owner PK
      string id PK
      json body
    }
    DATASET_VERSIONS {
      string owner PK
      string id PK
      string hash PK
      json body
    }
    EVALUATION_RUNS ||--|{ CASE_EXECUTIONS : schedules
    EVALUATION_RUNS {
      string id PK
      string owner
      string status
      string lease
      string dataset_hash
      json dataset
      json agent
      json config
    }
    CASE_EXECUTIONS {
      string id PK
      string run_id FK
      string case_id
      int trial
      string trace_id UK
      json body
    }
    COMPARISONS {
      string id PK
      string owner
      json body
    }
```

Dataset versions hash canonical JSON, and runs carry their own dataset and agent snapshots. Case IDs are deterministic functions of run, case and trial. Events, assertions and final observations share the execution transaction. This simplifies complete trace reads and deletion while adding read amplification for large analytics queries.

## Worker behavior

- A healthy worker refreshes ownership while awaiting cases. Concurrent workers contend on an atomic claim update.
- A crashed worker’s synthetic case can be rerun after lease expiry. Already persisted case results remain resolved and stale workers cannot overwrite a newer result.
- An interrupted external call is marked PARTIAL because it may have performed an effect before disconnecting. The evaluator does not submit it again. Inspect the target state before launching another evaluation.
- A failed assertion belongs to a case; a run with resolved failures can still be COMPLETED.
- Each run supports at most eight concurrently executing cases and 500 total executions. The run budget includes queue time. The reliable fixture retries a transient tool failure at most once, with seeded jitter.
- Read APIs poll run and case state as the browser’s live-progress transport.

SQLite provides a single-writer local deployment. The schema and SQL statements also target PostgreSQL. The Docker recipe runs migrations before the API and starts the worker after readiness. PostgreSQL runtime verification depends on a running Docker daemon or reachable test database.

## Data and observability

Trace identifiers use 128-bit hex strings and span identifiers use 64-bit hex strings. Each case links its trace, target version, evidence, tool results and assertion results. Fault events explicitly record the synthetic boundary, seed, and triggered occurrence. Optional OTLP export sends case metrics and identifiers. Local storage holds detailed observations.
