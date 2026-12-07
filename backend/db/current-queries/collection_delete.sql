-- name: CollectionDeleteRequest :one
SELECT collection_id, expected_version, input_digest FROM app.collection_delete_requests
WHERE user_id = $1 AND request_key = $2;

-- name: LockOwnedCollectionForDelete :one
SELECT version FROM app.collections WHERE id = $1 AND user_id = $2 FOR UPDATE;

-- name: CollectionHasActiveJobs :one
SELECT EXISTS(SELECT 1 FROM app.generation_jobs WHERE collection_id = $1 AND status IN ('queued', 'running'));

-- name: RecordCollectionDelete :exec
INSERT INTO app.collection_delete_requests(user_id, request_key, collection_id, expected_version, input_digest)
VALUES ($1, $2, $3, $4, $5);

-- name: DeleteOwnedCollection :execrows
DELETE FROM app.collections WHERE id = $1 AND user_id = $2 AND version = $3;
