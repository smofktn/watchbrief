-- +goose Up
GRANT UPDATE (display_order) ON app.watch_targets TO watchbrief_api;

-- +goose Down
REVOKE UPDATE (display_order) ON app.watch_targets FROM watchbrief_api;
