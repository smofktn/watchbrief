-- Explicit administrator step; fail if already present, never replace credentials.
CREATE ROLE watchbrief_worker NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT CONNECT ON DATABASE watchbrief TO watchbrief_worker;
GRANT USAGE ON SCHEMA app TO watchbrief_worker;
ALTER ROLE watchbrief_worker IN DATABASE watchbrief SET search_path = app, pg_catalog;
