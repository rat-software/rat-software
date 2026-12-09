#!/usr/bin/env bash
# Start of the database container: who may connect (pg_hba.conf), TLS for the backend servers, then PostgreSQL.
#   - the RAT containers of this machine (same Docker network) and this machine itself: password
#   - the backend servers in DB_BACKEND_HOSTS: password, and only encrypted (TLS)
#   - nobody else, even if the port is reachable
set -euo pipefail

conf=/var/lib/postgresql/rat
mkdir -p "$conf"

{
  echo "# written at every start by docker/postgres/db-start.sh"
  echo "local   all  all                  trust"
  echo "host    all  all  127.0.0.1/32    scram-sha-256"
  echo "host    all  all  ::1/128         scram-sha-256"
  echo "host    all  all  samenet         scram-sha-256"
  for host in ${DB_BACKEND_HOSTS:-}; do
    case "$host" in */*) net="$host" ;; *:*) net="$host/128" ;; *) net="$host/32" ;; esac
    echo "hostssl all  all  $net  scram-sha-256"
  done
} > "$conf/pg_hba.conf"

# a self-signed certificate for TLS (created once; the connection is encrypted, the backends use sslmode=require)
if [ ! -s "$conf/server.key" ]; then
  openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj "/CN=rat-database" \
    -keyout "$conf/server.key" -out "$conf/server.crt" 2>/dev/null
fi
chmod 600 "$conf/server.key"
chown -R postgres:postgres "$conf" 2>/dev/null || true

exec docker-entrypoint.sh postgres \
  -c hba_file="$conf/pg_hba.conf" \
  -c ssl=on -c ssl_cert_file="$conf/server.crt" -c ssl_key_file="$conf/server.key" \
  -c password_encryption=scram-sha-256
