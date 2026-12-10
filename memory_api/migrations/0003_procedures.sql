CREATE TABLE IF NOT EXISTS approved_procedures (
    id TEXT PRIMARY KEY,
    candidate_observation_id TEXT NOT NULL UNIQUE REFERENCES observations(id),
    candidate_source_id TEXT NOT NULL REFERENCES sources(id),
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    scope_type TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    body TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    authority TEXT NOT NULL DEFAULT '',
    confidence TEXT NOT NULL DEFAULT '',
    candidate_digest TEXT NOT NULL,
    approval_digest TEXT NOT NULL UNIQUE,
    approval_actor TEXT NOT NULL,
    approval_reason TEXT NOT NULL,
    lifecycle_status TEXT NOT NULL DEFAULT 'approved',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(scope_type, scope_id, name, version)
);

CREATE INDEX IF NOT EXISTS idx_approved_procedures_scope
    ON approved_procedures(scope_type, scope_id, lifecycle_status);
