-- +goose Up
GRANT UPDATE (enabled) ON app.collections TO watchbrief_api;

-- +goose Down
REVOKE UPDATE (enabled) ON app.collections FROM watchbrief_api;
