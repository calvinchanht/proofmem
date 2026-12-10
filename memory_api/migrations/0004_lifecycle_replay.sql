CREATE TABLE IF NOT EXISTS lifecycle_requests (
    operation TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    status TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(operation, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_lifecycle_requests_updated
    ON lifecycle_requests(operation, updated_at);

CREATE TABLE IF NOT EXISTS lifecycle_candidate_results (
    operation TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    candidate_key TEXT NOT NULL,
    candidate_digest TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(operation, idempotency_key, candidate_key),
    FOREIGN KEY(operation, idempotency_key)
        REFERENCES lifecycle_requests(operation, idempotency_key)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_lifecycle_candidate_results_status
    ON lifecycle_candidate_results(operation, idempotency_key, status);
