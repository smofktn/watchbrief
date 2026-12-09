-- name: LockGenerationAttemptFailure :one
UPDATE app.generation_attempts SET status = status
WHERE id = sqlc.arg(attempt_id)
RETURNING generation_job_id, status, started_at, heartbeat_at, failure_type;

-- name: FailGenerationAttemptKnown :execrows
UPDATE app.generation_attempts
SET status = 'failed', failure_type = sqlc.arg(failure_type),
    finished_at = sqlc.arg(finished_at), heartbeat_at = sqlc.arg(finished_at)
WHERE id = sqlc.arg(attempt_id) AND status = 'running'
  AND heartbeat_at <= sqlc.arg(finished_at);
