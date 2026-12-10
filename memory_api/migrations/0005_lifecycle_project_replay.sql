CREATE TABLE lifecycle_requests_v2 (
    operation TEXT NOT NULL,
    project_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    status TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(operation, project_id, idempotency_key)
);

INSERT INTO lifecycle_requests_v2(
    operation, project_id, idempotency_key, request_digest,
    status, response_json, created_at, updated_at
)
SELECT
    operation,
    COALESCE(json_extract(response_json, '$.boundary.project_id'), 'default'),
    idempotency_key,
    request_digest,
    status,
    response_json,
    created_at,
    updated_at
FROM lifecycle_requests;

CREATE TABLE lifecycle_candidate_results_v2 (
    operation TEXT NOT NULL,
    project_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    candidate_key TEXT NOT NULL,
    candidate_digest TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(operation, project_id, idempotency_key, candidate_key),
    FOREIGN KEY(operation, project_id, idempotency_key)
        REFERENCES lifecycle_requests_v2(operation, project_id, idempotency_key)
        ON DELETE CASCADE
);

INSERT INTO lifecycle_candidate_results_v2(
    operation, project_id, idempotency_key, candidate_key,
    candidate_digest, status, result_json, created_at, updated_at
)
SELECT
    candidate.operation,
    COALESCE(json_extract(request.response_json, '$.boundary.project_id'), 'default'),
    candidate.idempotency_key,
    candidate.candidate_key,
    candidate.candidate_digest,
    candidate.status,
    candidate.result_json,
    candidate.created_at,
    candidate.updated_at
FROM lifecycle_candidate_results AS candidate
JOIN lifecycle_requests AS request
  ON request.operation = candidate.operation
 AND request.idempotency_key = candidate.idempotency_key;

DROP TABLE lifecycle_candidate_results;
DROP TABLE lifecycle_requests;
ALTER TABLE lifecycle_requests_v2 RENAME TO lifecycle_requests;
ALTER TABLE lifecycle_candidate_results_v2 RENAME TO lifecycle_candidate_results;

CREATE INDEX idx_lifecycle_requests_updated
    ON lifecycle_requests(operation, project_id, updated_at);

CREATE INDEX idx_lifecycle_candidate_results_status
    ON lifecycle_candidate_results(operation, project_id, idempotency_key, status);
