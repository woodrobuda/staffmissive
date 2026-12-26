#!/bin/sh
# Creates the least-privilege runtime role on first database initialisation (FIND-20261101-001).
#   $POSTGRES_USER  : owns the schema; used only by the one-shot `migrate` service.
#   staffmissive_app  : runtime role used by `api`; DML only, no DDL, append-only on audit_events
#                     (grants/revokes and triggers applied by migration 0006).
set -eu
: "${STAFFMISSIVE_APP_DB_PASSWORD:?set STAFFMISSIVE_APP_DB_PASSWORD}"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_pw="$STAFFMISSIVE_APP_DB_PASSWORD" <<'SQL'
CREATE ROLE staffmissive_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO staffmissive_app;
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO staffmissive_app', current_database()) \gexec
SQL
