CREATE TABLE IF NOT EXISTS runtime_tasks (
    task_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
    title TEXT NOT NULL, status TEXT NOT NULL, scope_json TEXT NOT NULL,
    identity TEXT NOT NULL, capabilities_json TEXT NOT NULL,
    input_contract_json TEXT NOT NULL, output_contract_json TEXT NOT NULL,
    input_json TEXT NOT NULL, output_json TEXT, evidence_json TEXT,
    correlation_id TEXT NOT NULL, parent_task_id TEXT, attempt INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL, timeout_seconds INTEGER NOT NULL,
    lease_until TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE(user_id, idempotency_key)
);
CREATE TABLE IF NOT EXISTS runtime_task_dependencies (
    user_id TEXT NOT NULL, task_id TEXT NOT NULL, depends_on_task_id TEXT NOT NULL,
    PRIMARY KEY(user_id, task_id, depends_on_task_id)
);
CREATE TABLE IF NOT EXISTS runtime_task_events (
    event_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, task_id TEXT NOT NULL,
    event_type TEXT NOT NULL, source TEXT NOT NULL, details_json TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runtime_tasks_ready ON runtime_tasks(user_id,status,created_at);
CREATE INDEX IF NOT EXISTS idx_runtime_task_dependencies ON runtime_task_dependencies(user_id,depends_on_task_id);
CREATE INDEX IF NOT EXISTS idx_runtime_task_events ON runtime_task_events(user_id,task_id,occurred_at);
