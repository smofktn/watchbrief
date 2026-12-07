-- +goose Up
-- A successful retry survives deletion without retaining current configuration.
CREATE TABLE app.collection_delete_requests (
    user_id text COLLATE "C" NOT NULL REFERENCES app.users(id) ON DELETE RESTRICT,
    request_key text COLLATE "C" NOT NULL CHECK (request_key ~ '^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'),
    collection_id text COLLATE "C" NOT NULL CHECK (collection_id ~ '^[0-7][0-9A-HJKMNP-TV-Z]{25}$'),
    expected_version bigint NOT NULL CHECK (expected_version > 0),
    input_digest bytea NOT NULL CHECK (octet_length(input_digest) = 32),
    PRIMARY KEY (user_id, request_key)
);
GRANT SELECT, INSERT ON app.collection_delete_requests TO watchbrief_api;
GRANT DELETE ON app.collections TO watchbrief_api;

-- +goose Down
REVOKE DELETE ON app.collections FROM watchbrief_api;
DROP TABLE app.collection_delete_requests;
