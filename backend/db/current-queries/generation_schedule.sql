-- name: ListEnabledGenerationSchedules :many
SELECT c.id AS collection_id, c.version, s.id AS schedule_id, s.cron_expression
FROM app.collections c
JOIN app.collection_schedules s ON s.collection_id = c.id
WHERE c.enabled
ORDER BY c.id;
