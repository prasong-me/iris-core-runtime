CREATE TABLE IF NOT EXISTS context_items (
    id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('stable_fact','preference','active_project','decision','dislike')),
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    source_evidence TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_context_user_category ON context_items(user_id, category);
CREATE INDEX IF NOT EXISTS idx_context_user_updated ON context_items(user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS context_audit (
    event_id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    action TEXT NOT NULL,
    source TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    details TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_context_audit_user_time ON context_audit(user_id, occurred_at DESC);
