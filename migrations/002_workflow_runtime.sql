CREATE TABLE IF NOT EXISTS workflow_definitions (
    workflow_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    architecture_json TEXT NOT NULL,
    expected_steps INTEGER NOT NULL,
    source TEXT NOT NULL,
    source_evidence TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (workflow_id, user_id, version)
);
CREATE TABLE IF NOT EXISTS workflow_steps (
    workflow_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    step_no INTEGER NOT NULL,
    step_json TEXT NOT NULL,
    PRIMARY KEY (workflow_id, user_id, version, step_no),
    FOREIGN KEY (workflow_id, user_id, version)
      REFERENCES workflow_definitions(workflow_id, user_id, version)
);
CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id UUID PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    current_step INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_events (
    event_id UUID PRIMARY KEY,
    run_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    step_no INTEGER,
    source TEXT NOT NULL,
    details TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflow_user ON workflow_definitions(user_id, workflow_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_user ON workflow_runs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_events_run ON workflow_events(user_id, run_id, occurred_at);
