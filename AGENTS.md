# AgentProbe engineering instructions

Work in small, verified vertical slices. Keep target execution, assertions, durable scheduling and persistence independently testable. Preserve dataset and agent snapshots on each run. Record only observable behavior and redact credentials before persistence.

Use the built-in synthetic fixtures for fault injection. External targets require operator configuration and explicit local authorization. Never retry a potentially committed external write automatically. Keep the default workflow offline and update the implementation status with measured evidence.

Run backend tests, the deterministic benchmark and frontend checks before claiming completion. Keep external deployments and credential changes out of routine development.
