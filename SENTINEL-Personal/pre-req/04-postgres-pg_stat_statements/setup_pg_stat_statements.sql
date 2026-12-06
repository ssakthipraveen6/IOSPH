-- Run as DBA superuser on each monitored PostgreSQL 16 database (requires shared_preload_libraries = 'pg_stat_statements').
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sentinel_ro') THEN
    CREATE ROLE sentinel_ro WITH LOGIN PASSWORD 'REPLACE_WITH_CYBERARK_SECRET';
  END IF;
END
$$;

GRANT pg_read_all_stats TO sentinel_ro;
GRANT USAGE ON SCHEMA public TO sentinel_ro;
