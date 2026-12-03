#!/bin/sh
# Runs once, when the Postgres data volume is first created.
# Creates the restricted application role (row-level security applies to it)
# and the separate database used by the automated tests.
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
CREATE ROLE ${APP_DB_ROLE} LOGIN PASSWORD '${APP_DB_PASSWORD}'
  NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
CREATE DATABASE ${POSTGRES_DB}_test OWNER ${POSTGRES_USER};
EOSQL
