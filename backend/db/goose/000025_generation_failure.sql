-- +goose Up
GRANT SELECT (failure_type) ON app.generation_attempts TO watchbrief_worker;

-- +goose Down
REVOKE SELECT (failure_type) ON app.generation_attempts FROM watchbrief_worker;
