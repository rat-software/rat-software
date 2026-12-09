"""
Database backup before a migration (called by deploy/rat-deploy.sh in the folder rat-frontend):

    python db_backup.py <file.dump>

The connection comes from SQLALCHEMY_DATABASE_URI (environment, else rat-frontend/.env). The password is
handed to pg_dump in the environment (PGPASSWORD), never on the command line: arguments are visible to every
user of the server in the process list, and in logs.
"""
import os
import shlex
import subprocess
import sys
from urllib.parse import parse_qs, unquote, urlsplit


def pg_env(uri, base=None):
    """The libpq environment variables for a SQLAlchemy/PostgreSQL connection string."""
    u = urlsplit(uri.replace('postgresql+psycopg2://', 'postgresql://', 1))
    if u.scheme not in ('postgresql', 'postgres'):
        raise ValueError('SQLALCHEMY_DATABASE_URI is not a PostgreSQL address')
    env = dict(base if base is not None else os.environ)
    env.update(PGHOST=u.hostname or 'localhost', PGPORT=str(u.port or 5432), PGUSER=unquote(u.username or ''),
               PGPASSWORD=unquote(u.password or ''), PGDATABASE=unquote(u.path.lstrip('/')))
    sslmode = parse_qs(u.query).get('sslmode')
    if sslmode:
        env['PGSSLMODE'] = sslmode[0]
    return env


def main(argv):
    if len(argv) != 2:
        sys.exit('usage: python db_backup.py <file.dump>')
    uri = os.environ.get('SQLALCHEMY_DATABASE_URI')
    if not uri:
        from dotenv import dotenv_values
        uri = dotenv_values('.env').get('SQLALCHEMY_DATABASE_URI')
    if not uri:
        sys.exit('SQLALCHEMY_DATABASE_URI not found (environment or rat-frontend/.env)')
    try:
        env = pg_env(uri)
    except ValueError as e:
        sys.exit(str(e))
    # PG_DUMP in /etc/rat-deploy.conf: pg_dump must be at least as new as the database server
    command = shlex.split(os.environ.get('RAT_PG_DUMP') or 'pg_dump')
    return subprocess.call(command + ['--format=custom', '--file=' + argv[1]], env=env)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
