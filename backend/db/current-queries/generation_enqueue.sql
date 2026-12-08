-- name: GenerationCollectionOwner :one
SELECT user_id FROM app.collections WHERE id = $1;

-- name: ReadEnqueuedGeneration :one
SELECT id, scheduled_at, queued_at FROM app.generation_jobs
WHERE collection_id = $1 AND scheduled_at = $2;

-- name: InsertEnqueuedGeneration :exec
INSERT INTO app.generation_jobs
    (id, user_id, collection_id, collection_name, input_snapshot, scheduled_at, queued_at, status)
VALUES ($1, $2, $3, $4, $5, $6, $7, 'queued');
