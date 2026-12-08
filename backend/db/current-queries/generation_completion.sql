-- name: LockGenerationAttemptCompletion :one
UPDATE app.generation_attempts SET status = status
WHERE id = sqlc.arg(attempt_id)
RETURNING generation_job_id, status AS attempt_status, started_at, heartbeat_at;

-- name: LockGenerationJobCompletion :one
UPDATE app.generation_jobs SET status = status
WHERE id = sqlc.arg(job_id)
RETURNING status AS job_status, queued_at;

-- name: GenerationCompletionReportID :one
SELECT id FROM app.reports WHERE generation_attempt_id = sqlc.arg(attempt_id);

-- name: ReadGenerationCompletion :one
SELECT a.generation_job_id, a.status AS attempt_status, a.started_at, a.heartbeat_at,
       j.status AS job_status, j.queued_at, r.id AS report_id
FROM app.generation_attempts a
JOIN app.generation_jobs j ON j.id = a.generation_job_id
LEFT JOIN app.reports r ON r.generation_attempt_id = a.id
WHERE a.id = sqlc.arg(attempt_id) AND j.id = sqlc.arg(job_id);

-- name: InsertGenerationReport :exec
INSERT INTO app.reports(id, generation_attempt_id, body_markdown, summary_markdown, updates_started_at)
VALUES (sqlc.arg(id), sqlc.arg(generation_attempt_id), sqlc.arg(body_markdown), sqlc.arg(summary_markdown), sqlc.arg(updates_started_at));

-- name: InsertGenerationTargetResult :exec
INSERT INTO app.report_target_results(id, report_id, target_id, target_name, display_order, status, ai_summary_markdown)
VALUES (sqlc.arg(id), sqlc.arg(report_id), sqlc.arg(target_id), sqlc.arg(target_name), sqlc.arg(display_order), sqlc.arg(status), sqlc.arg(ai_summary_markdown));

-- name: InsertGenerationFact :exec
INSERT INTO app.report_facts(id, report_target_result_id, fact_kind, content_markdown, display_order)
VALUES (sqlc.arg(id), sqlc.arg(report_target_result_id), sqlc.arg(fact_kind), sqlc.arg(content_markdown), sqlc.arg(display_order));

-- name: InsertGenerationSource :exec
INSERT INTO app.report_sources(id, report_target_result_id, source_id, source_kind, source_name, source_url)
VALUES (sqlc.arg(id), sqlc.arg(report_target_result_id), sqlc.narg(source_id), sqlc.arg(source_kind), sqlc.arg(source_name), sqlc.arg(source_url));

-- name: InsertGenerationFactSource :exec
INSERT INTO app.fact_sources(id, report_fact_id, report_source_id)
VALUES (sqlc.arg(id), sqlc.arg(report_fact_id), sqlc.arg(report_source_id));

-- name: InsertGenerationSourceFailure :exec
INSERT INTO app.report_source_failures(id, report_target_result_id, source_id, source_kind, source_name, source_url, reason)
VALUES (sqlc.arg(id), sqlc.arg(report_target_result_id), sqlc.narg(source_id), sqlc.arg(source_kind), sqlc.arg(source_name), sqlc.arg(source_url), sqlc.arg(reason));

-- name: SucceedGenerationAttempt :execrows
UPDATE app.generation_attempts
SET heartbeat_at = sqlc.arg(finished_at), finished_at = sqlc.arg(finished_at), status = 'succeeded', failure_type = NULL
WHERE id = sqlc.arg(attempt_id) AND status = 'running' AND heartbeat_at <= sqlc.arg(finished_at);

-- name: SucceedGenerationJob :execrows
UPDATE app.generation_jobs SET status = 'succeeded'
WHERE id = sqlc.arg(job_id) AND status = 'running';

-- name: FailGenerationAttemptPersistence :execrows
UPDATE app.generation_attempts
SET heartbeat_at = sqlc.arg(finished_at), finished_at = sqlc.arg(finished_at), status = 'failed', failure_type = 'persistence_error'
WHERE id = sqlc.arg(attempt_id) AND status = 'running' AND heartbeat_at <= sqlc.arg(finished_at);

-- name: FailGenerationJobPersistence :execrows
UPDATE app.generation_jobs SET status = 'failed'
WHERE id = sqlc.arg(job_id) AND status = 'running';
