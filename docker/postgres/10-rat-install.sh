#!/usr/bin/env bash
# First start of a new, empty database: the RAT schema and the reference data (countries, languages, question
# types, classifiers) from install-database/rat-db-install.sql. The frontend then brings it to the current
# version (flask db upgrade). Not run again once the database exists.
#
# The file is a pg_dump that also creates the schema "public"; a new database has it already, so that one
# statement is left out. Everything else must succeed (ON_ERROR_STOP): a half-installed database would only
# show up later as strange errors.
set -euo pipefail
echo "RAT: installing the database schema and reference data"
sed -E '/^CREATE SCHEMA public;\r?$/d' /rat/rat-db-install.sql \
  | psql -v ON_ERROR_STOP=1 --quiet --username "$POSTGRES_USER" --dbname "$POSTGRES_DB"
# the mark the frontend checks: without it, an interrupted installation would look like a working database
psql -v ON_ERROR_STOP=1 --quiet --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -c "COMMENT ON DATABASE \"$POSTGRES_DB\" IS 'RAT installed'"
echo "RAT: database installed"
