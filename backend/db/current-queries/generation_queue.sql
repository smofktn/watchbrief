-- name: LockGenerationClaim :exec
SELECT pg_advisory_xact_lock(hashtextextended('generation-claim:' || sqlc.arg(attempt_id)::text, 19));

-- name: ReadGenerationClaim :one
SELECT j.id AS job_id, a.id AS attempt_id, j.user_id, j.collection_id, j.collection_name,
       j.input_snapshot, j.scheduled_at, j.queued_at, a.started_at,
       j.status AS job_status, a.status AS attempt_status
FROM app.generation_attempts a JOIN app.generation_jobs j ON j.id = a.generation_job_id
WHERE a.id = $1;

-- name: GenerationCandidateCollections :many
SELECT collection_id FROM (
    SELECT DISTINCT ON (j.collection_id) j.collection_id, j.scheduled_at, j.id
    FROM app.generation_jobs j
    WHERE j.status = 'queued' AND j.collection_id IS NOT NULL
      AND j.scheduled_at <= sqlc.arg(as_of)::timestamptz AND j.queued_at <= sqlc.arg(as_of)::timestamptz
      AND NOT EXISTS (SELECT 1 FROM app.generation_jobs active WHERE active.collection_id = j.collection_id AND active.status = 'running')
    ORDER BY j.collection_id, j.scheduled_at, j.id
) candidates ORDER BY scheduled_at, id;

-- name: TryGenerationCollectionLock :one
SELECT pg_try_advisory_xact_lock(hashtextextended('generation-collection:' || sqlc.arg(collection_id)::text, 19))::boolean AS acquired;

-- name: LockGenerationCandidate :one
WITH first_job AS MATERIALIZED (
    SELECT pending.id FROM app.generation_jobs pending
    WHERE pending.collection_id = sqlc.arg(collection_id) AND pending.status = 'queued'
      AND pending.scheduled_at <= sqlc.arg(as_of)::timestamptz AND pending.queued_at <= sqlc.arg(as_of)::timestamptz
    ORDER BY pending.scheduled_at, pending.id LIMIT 1
)
SELECT j.id FROM app.generation_jobs j JOIN first_job first ON first.id = j.id
WHERE j.status = 'queued' AND NOT EXISTS (
    SELECT 1 FROM app.generation_jobs active WHERE active.collection_id = j.collection_id AND active.status = 'running'
)
FOR UPDATE OF j SKIP LOCKED;

-- name: StartGenerationJob :execrows
UPDATE app.generation_jobs SET status = 'running' WHERE id = $1 AND status = 'queued';

-- name: CreateGenerationAttempt :exec
INSERT INTO app.generation_attempts(id, generation_job_id, attempt_number, started_at, heartbeat_at, status)
VALUES (sqlc.arg(id), sqlc.arg(generation_job_id), 1, sqlc.arg(started_at), sqlc.arg(started_at), 'running');
