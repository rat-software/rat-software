"""Background report exports

Large studies took too long to export within one web request. The export
page now queues an export_job; export_worker.py builds the ZIP (Excel + CSV,
optionally the archive of screenshots and source code) and the page offers
it for download until it expires.

Revision ID: 0006_export_job
Revises: 0005_relative_ai_source_urls
Create Date: 2026-11-15
"""
from alembic import op

revision = '0006_export_job'
down_revision = '0005_relative_ai_source_urls'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS export_job (
            id SERIAL PRIMARY KEY,
            study INTEGER NOT NULL REFERENCES study(id) ON DELETE CASCADE,
            "user" INTEGER REFERENCES "user"(id) ON DELETE SET NULL,
            sheets TEXT,
            include_archive BOOLEAN NOT NULL DEFAULT false,
            status VARCHAR(20) NOT NULL DEFAULT 'queued',
            progress VARCHAR(200),
            file_name VARCHAR(255),
            file_size BIGINT,
            error TEXT,
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
            started_at TIMESTAMP WITHOUT TIME ZONE,
            heartbeat_at TIMESTAMP WITHOUT TIME ZONE,
            finished_at TIMESTAMP WITHOUT TIME ZONE,
            expires_at TIMESTAMP WITHOUT TIME ZONE,
            notified BOOLEAN NOT NULL DEFAULT false
        )""")
    op.execute('CREATE INDEX IF NOT EXISTS ix_export_job_study ON export_job (study)')
    op.execute('CREATE INDEX IF NOT EXISTS ix_export_job_status ON export_job (status)')


def downgrade():
    op.execute('DROP TABLE IF EXISTS export_job')
