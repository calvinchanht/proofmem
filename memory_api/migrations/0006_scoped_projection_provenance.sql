ALTER TABLE tasks ADD COLUMN boundary_scope_type TEXT NOT NULL DEFAULT 'project' CHECK (boundary_scope_type IN ('project', 'workspace', 'agent', 'team', 'global'));
ALTER TABLE tasks ADD COLUMN boundary_privacy TEXT NOT NULL DEFAULT 'project_only' CHECK (boundary_privacy IN ('project_only', 'linked_projects', 'shared_team', 'public_reference'));
ALTER TABLE tasks ADD COLUMN boundary_project_id TEXT NOT NULL DEFAULT 'default' CHECK (boundary_privacy <> 'project_only' OR boundary_project_id <> '');
ALTER TABLE tasks ADD COLUMN boundary_workspace_id TEXT NOT NULL DEFAULT '';
ALTER TABLE tasks ADD COLUMN boundary_agent_id TEXT NOT NULL DEFAULT 'default';
ALTER TABLE tasks ADD COLUMN boundary_origin TEXT NOT NULL DEFAULT 'legacy' CHECK (boundary_origin IN ('legacy', 'explicit', 'source_derived', 'reviewed_migration'));

ALTER TABLE preferences RENAME TO preferences_legacy;

CREATE TABLE preferences (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source_id TEXT REFERENCES sources(id),
    confidence REAL NOT NULL DEFAULT 0.8,
    belief_status TEXT NOT NULL DEFAULT 'active',
    review_status TEXT NOT NULL DEFAULT 'unreviewed',
    boundary_scope_type TEXT NOT NULL DEFAULT 'project' CHECK (boundary_scope_type IN ('project', 'workspace', 'agent', 'team', 'global')),
    boundary_privacy TEXT NOT NULL DEFAULT 'project_only' CHECK (boundary_privacy IN ('project_only', 'linked_projects', 'shared_team', 'public_reference')),
    boundary_project_id TEXT NOT NULL DEFAULT 'default' CHECK (boundary_privacy <> 'project_only' OR boundary_project_id <> ''),
    boundary_workspace_id TEXT NOT NULL DEFAULT '',
    boundary_agent_id TEXT NOT NULL DEFAULT 'default',
    boundary_origin TEXT NOT NULL DEFAULT 'legacy' CHECK (boundary_origin IN ('legacy', 'explicit', 'source_derived', 'reviewed_migration')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(
        actor,
        key,
        boundary_scope_type,
        boundary_privacy,
        boundary_project_id,
        boundary_workspace_id,
        boundary_agent_id
    )
);

INSERT INTO preferences(
    id, actor, key, value, source_id, confidence, belief_status,
    review_status, created_at, updated_at
)
SELECT
    id, actor, key, value, source_id, confidence, belief_status,
    review_status, created_at, updated_at
FROM preferences_legacy;

DROP TABLE preferences_legacy;

ALTER TABLE write_audits ADD COLUMN source_id TEXT REFERENCES sources(id);
ALTER TABLE write_audits ADD COLUMN boundary_json TEXT NOT NULL DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_tasks_boundary
ON tasks(boundary_project_id, boundary_scope_type, boundary_privacy);

CREATE INDEX IF NOT EXISTS idx_preferences_boundary
ON preferences(boundary_project_id, boundary_scope_type, boundary_privacy);
