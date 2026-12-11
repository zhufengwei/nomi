-- Grant the minimum runtime privileges after schema creation.
--
-- Run as the database owner or migration role:
--   psql -v ON_ERROR_STOP=1 -d "$POSTGRES_DB" -f backend/scripts/grant_runtime_role.sql
--
-- The runtime role satisfies every NOMI requirement:
--   NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
-- and is never the owner of a schema, table, sequence or function.

GRANT USAGE ON SCHEMA public TO nomi_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO nomi_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO nomi_runtime;
