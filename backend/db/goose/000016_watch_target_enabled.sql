-- +goose Up
GRANT UPDATE (enabled) ON app.watch_targets TO watchbrief_api;

-- +goose Down
REVOKE UPDATE (enabled) ON app.watch_targets FROM watchbrief_api;
