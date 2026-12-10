CREATE TABLE IF NOT EXISTS memory_links (
    id TEXT PRIMARY KEY,
    source_record_type TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    link_type TEXT NOT NULL,
    target_record_type TEXT NOT NULL,
    target_record_id TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT 'default',
    created_at TEXT NOT NULL
);
