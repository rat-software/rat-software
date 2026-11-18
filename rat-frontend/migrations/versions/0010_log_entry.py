"""Central log in the database

log_entry: log lines of all RAT processes on all servers (backend: scraper, classifier,
query sampler, controllers; frontend: web app, export worker, e-mails), written in batches by
rat-backend/rat_logging.py (DatabaseLogHandler). The log files on each server stay as a fallback.
logged_at is UTC. Old rows are removed by the writers after RAT_DB_LOG_RETENTION_DAYS (30).

Revision ID: 0010_log_entry
Revises: 0009_classifier_versions
Create Date: 2026-11-18
"""
from alembic import op

revision = '0010_log_entry'
down_revision = '0009_classifier_versions'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS log_entry (
            id BIGSERIAL PRIMARY KEY,
            logged_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            level VARCHAR(10) NOT NULL,
            component VARCHAR(60) NOT NULL,
            server VARCHAR(120) NOT NULL DEFAULT '',
            pid INTEGER,
            source VARCHAR(30) NOT NULL,
            message TEXT NOT NULL,
            details TEXT
        )""")
    op.execute('CREATE INDEX IF NOT EXISTS ix_log_entry_logged_at ON log_entry (logged_at)')


def downgrade():
    op.execute('DROP TABLE IF EXISTS log_entry')
