CREATE TABLE memory_store_binding (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    owner_agent_id TEXT NOT NULL CHECK (length(trim(owner_agent_id)) > 0),
    binding_source TEXT NOT NULL CHECK (binding_source IN ('configured', 'reviewed_migration')),
    bound_at TEXT NOT NULL
);
