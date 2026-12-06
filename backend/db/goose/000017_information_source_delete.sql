-- +goose Up
GRANT DELETE ON app.information_sources TO watchbrief_api;

-- +goose Down
REVOKE DELETE ON app.information_sources FROM watchbrief_api;
