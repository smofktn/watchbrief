-- Explicit administrator step; do not replace an existing role or credentials.
CREATE ROLE watchbrief_scheduler NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT CONNECT ON DATABASE watchbrief TO watchbrief_scheduler;
GRANT USAGE ON SCHEMA app TO watchbrief_scheduler;
ALTER ROLE watchbrief_scheduler IN DATABASE watchbrief SET search_path = app, pg_catalog;
