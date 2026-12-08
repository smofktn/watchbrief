-- name: UpdateGenerationHeartbeat :execrows
UPDATE app.generation_attempts
SET heartbeat_at = GREATEST(heartbeat_at, sqlc.arg(heartbeat_at)::timestamptz)
WHERE id = sqlc.arg(attempt_id)
  AND status = 'running'
  AND sqlc.arg(heartbeat_at)::timestamptz >= started_at;
