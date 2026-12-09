#!/usr/bin/env bash
# Start of the frontend container.
#   web     wait for the database, bring it to the current schema, register the classifiers, start Gunicorn
#   worker  wait until the web container has prepared the database, start the export worker
#   other   run that command (e.g. "flask --app app check-setup")
# Before an update, docker/rat makes a database backup; the migration here then runs on the new code.
set -euo pipefail

wait_for_db() {
  local uri="${SQLALCHEMY_DATABASE_URI:?SQLALCHEMY_DATABASE_URI is not set (docker/web.env)}"
  uri="${uri/postgresql+psycopg2:/postgresql:}"
  for _ in $(seq 1 150); do
    pg_isready -q -d "$uri" && break
    echo "waiting for the database ..."
    sleep 2
  done
  pg_isready -q -d "$uri" || { echo "the database does not answer" >&2; exit 1; }
  # complete: a database that was migrated before (restored from a dump, or started before), or a new one with
  # the mark docker/postgres/10-rat-install.sh sets at the very end of the installation
  local state
  state="$(psql -d "$uri" -tAc "SELECT CASE WHEN to_regclass('public.alembic_version') IS NOT NULL THEN 'ok'
                                     WHEN shobj_description(oid, 'pg_database') = 'RAT installed' THEN 'ok'
                                     ELSE 'incomplete' END
                                FROM pg_database WHERE datname = current_database()")"
  if [ "$state" != ok ]; then
    cat >&2 <<'EOF'
STOP: the database is not installed completely (its first start was interrupted or failed; see
"docker/rat logs db"). A NEW installation: remove it and start again (this deletes the database!):
    docker compose -f docker/compose.web.yml --env-file docker/web.env down
    docker volume rm rat-web_db && docker/rat start
Moving an existing RAT: restore the dump instead (docker/rat restore-db <file>).
EOF
    exit 1
  fi
}

schema_ready() {
  flask --app app schema-check 2>/dev/null | grep -q "The database matches app/models.py."
}

case "${1:-web}" in
  web)
    wait_for_db
    if [ "${RAT_MIGRATE:-true}" = true ]; then
      echo "database migration (flask db upgrade)"
      flask --app app db upgrade
    else
      # going back to an older version (docker/rat rebuild --no-migrate): its code does not know the newer
      # migrations, the database keeps its schema
      echo "no database migration (RAT_MIGRATE=false)"
    fi
    flask --app app schema-check
    flask --app app classifier-register --all
    exec gunicorn --workers "${GUNICORN_WORKERS:-3}" --timeout 300 --bind 0.0.0.0:5000 \
         --forwarded-allow-ips='*' --access-logfile - wsgi:app
    ;;
  worker)
    wait_for_db
    until schema_ready; do echo "waiting for the database migration ..."; sleep 5; done
    exec python export_worker.py
    ;;
  *)
    exec "$@"
    ;;
esac
