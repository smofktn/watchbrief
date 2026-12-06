-- +goose Up
GRANT DELETE ON app.collection_schedules TO watchbrief_api;

-- +goose Down
REVOKE DELETE ON app.collection_schedules FROM watchbrief_api;
