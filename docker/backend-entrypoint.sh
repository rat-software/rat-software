#!/usr/bin/env bash
# Start of the backend container: writes config/config_db.ini and config/config_sources.ini from the
# environment (docker/backend.env), then starts scraper, classifier and query sampler
# (backend_controller_start.py stays in the foreground).
#
# Stopping the container ends everything at once. The first reset run after the next start gives back what
# this server had taken (pages and classifications), so nothing waits for the hourly reset.
set -euo pipefail
cd /app/rat-backend

python - <<'PY'
import json
import os

def need(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"{name} is not set (docker/backend.env)")
    return value

db = {
    "database": need("RAT_DB_NAME"),
    "user": need("RAT_DB_USER"),
    "password": need("RAT_DB_PASSWORD"),
    "host": need("RAT_DB_HOST"),
    "port": os.environ.get("RAT_DB_PORT", "5432"),
}
with open("config/config_sources.ini.tpl", encoding="utf-8") as f:
    sources = json.load(f)
sources.update({
    "job_server": need("RAT_JOB_SERVER"),
    "storage-url": need("RAT_STORAGE_URL"),
    "api-key": need("RAT_STORAGE_API_KEY"),
    "headless": True,
    "log_dir": "logs",
})
# optional settings of config_sources.ini as RAT_SOURCES_<key> (e.g. RAT_SOURCES_COUNTRY=Germany)
for key in list(sources):
    env = "RAT_SOURCES_" + key.upper().replace("-", "_")
    if os.environ.get(env, "").strip():
        value = os.environ[env].strip()
        sources[key] = (value.lower() == "true") if value.lower() in ("true", "false") else (
            int(value) if value.lstrip("-").isdigit() else value)

old = os.umask(0o077)                     # the password file is readable by this user only
with open("config/config_db.ini", "w", encoding="utf-8") as f:
    json.dump(db, f, indent=2)
with open("config/config_sources.ini", "w", encoding="utf-8") as f:
    json.dump(sources, f, indent=2)
os.umask(old)
print(f"backend settings written (server {sources['job_server']}, database {db['host']}:{db['port']}/{db['database']})")
PY

# the query sampler's Google Ads settings come as a file (docker/query_sampler.env), if used
if [ -f /run/rat/query_sampler.env ]; then
  cp /run/rat/query_sampler.env query_sampler/.env
fi

if [ "$#" -gt 0 ]; then
  exec "$@"
fi
exec python backend_controller_start.py
