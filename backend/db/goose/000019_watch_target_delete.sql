-- +goose Up
GRANT DELETE ON app.watch_targets TO watchbrief_api;

-- +goose Down
REVOKE DELETE ON app.watch_targets FROM watchbrief_api;
