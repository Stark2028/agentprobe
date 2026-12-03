# Temporal workflow status

The shipped execution mode uses the SQLAlchemy job store and an independent worker. The lease, cancellation, deadlines and recovery tests cover this mode.

An optional Temporal executor is planned. It would use a deterministic workflow for case scheduling, activities for target calls and persistence, heartbeat-monitored ownership and stable execution IDs. External activities with ambiguous writes need verification or a non-retryable classification before automated retries can be enabled. There is no registered Temporal workflow or compose profile in the current implementation.
