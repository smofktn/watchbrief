-- +goose Up
-- Role creation is an explicit administrator operation, separate from migrations.
GRANT SELECT ON app.collections, app.collection_schedules, app.watch_targets, app.information_sources TO watchbrief_scheduler;
GRANT SELECT (id, collection_id, scheduled_at, queued_at, status) ON app.generation_jobs TO watchbrief_scheduler;
GRANT INSERT (id, user_id, collection_id, collection_name, input_snapshot, scheduled_at, queued_at, status) ON app.generation_jobs TO watchbrief_scheduler;
-- Invoker-rights consistency triggers read these columns, including for queued Jobs.
GRANT SELECT (id, generation_job_id, status, started_at) ON app.generation_attempts TO watchbrief_scheduler;
GRANT SELECT (id, generation_attempt_id, updates_started_at) ON app.reports TO watchbrief_scheduler;

-- +goose Down
REVOKE SELECT ON app.collections, app.collection_schedules, app.watch_targets, app.information_sources FROM watchbrief_scheduler;
REVOKE SELECT (id, collection_id, scheduled_at, queued_at, status), INSERT (id, user_id, collection_id, collection_name, input_snapshot, scheduled_at, queued_at, status) ON app.generation_jobs FROM watchbrief_scheduler;
REVOKE SELECT (id, generation_job_id, status, started_at) ON app.generation_attempts FROM watchbrief_scheduler;
REVOKE SELECT (id, generation_attempt_id, updates_started_at) ON app.reports FROM watchbrief_scheduler;
