-- +goose Up
-- Administrator prepares the role separately, never in a migration.
GRANT SELECT ON app.generation_jobs TO watchbrief_worker;
GRANT UPDATE (status) ON app.generation_jobs TO watchbrief_worker;
GRANT SELECT (id, generation_job_id, started_at, status) ON app.generation_attempts TO watchbrief_worker;
GRANT INSERT (id, generation_job_id, attempt_number, started_at, heartbeat_at, status) ON app.generation_attempts TO watchbrief_worker;
-- Existing invoker-rights consistency/ownership triggers need these columns.
GRANT SELECT (id, user_id) ON app.collections TO watchbrief_worker;
GRANT SELECT (id, generation_attempt_id, updates_started_at) ON app.reports TO watchbrief_worker;

-- +goose Down
REVOKE SELECT, UPDATE (status) ON app.generation_jobs FROM watchbrief_worker;
REVOKE SELECT (id, generation_job_id, started_at, status), INSERT (id, generation_job_id, attempt_number, started_at, heartbeat_at, status) ON app.generation_attempts FROM watchbrief_worker;
REVOKE SELECT (id, user_id) ON app.collections FROM watchbrief_worker;
REVOKE SELECT (id, generation_attempt_id, updates_started_at) ON app.reports FROM watchbrief_worker;
