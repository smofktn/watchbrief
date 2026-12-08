-- +goose Up
-- The Worker stores only completed Report data and final state; no settings or history mutation.
GRANT UPDATE (heartbeat_at, finished_at, status, failure_type) ON app.generation_attempts TO watchbrief_worker;
GRANT SELECT (heartbeat_at) ON app.generation_attempts TO watchbrief_worker;
GRANT INSERT (id, generation_attempt_id, body_markdown, summary_markdown, updates_started_at) ON app.reports TO watchbrief_worker;
GRANT INSERT (id, report_id, target_id, target_name, display_order, status, ai_summary_markdown) ON app.report_target_results TO watchbrief_worker;
GRANT INSERT (id, report_target_result_id, fact_kind, content_markdown, display_order) ON app.report_facts TO watchbrief_worker;
GRANT INSERT (id, report_target_result_id, source_id, source_kind, source_name, source_url) ON app.report_sources TO watchbrief_worker;
GRANT INSERT (id, report_fact_id, report_source_id) ON app.fact_sources TO watchbrief_worker;
GRANT INSERT (id, report_target_result_id, source_id, source_kind, source_name, source_url, reason) ON app.report_source_failures TO watchbrief_worker;

-- +goose Down
REVOKE UPDATE (heartbeat_at, finished_at, status, failure_type) ON app.generation_attempts FROM watchbrief_worker;
REVOKE SELECT (heartbeat_at) ON app.generation_attempts FROM watchbrief_worker;
REVOKE INSERT (id, generation_attempt_id, body_markdown, summary_markdown, updates_started_at) ON app.reports FROM watchbrief_worker;
REVOKE INSERT (id, report_id, target_id, target_name, display_order, status, ai_summary_markdown) ON app.report_target_results FROM watchbrief_worker;
REVOKE INSERT (id, report_target_result_id, fact_kind, content_markdown, display_order) ON app.report_facts FROM watchbrief_worker;
REVOKE INSERT (id, report_target_result_id, source_id, source_kind, source_name, source_url) ON app.report_sources FROM watchbrief_worker;
REVOKE INSERT (id, report_fact_id, report_source_id) ON app.fact_sources FROM watchbrief_worker;
REVOKE INSERT (id, report_target_result_id, source_id, source_kind, source_name, source_url, reason) ON app.report_source_failures FROM watchbrief_worker;
