"""Wrong participant codes, for locking after too many attempts

Participants log in with a user name and a 4-digit code (10,000 possibilities).
Wrong codes are recorded so that a user name is locked for 15 minutes after
10 wrong codes and one IP address gets at most 50 wrong codes per 15 minutes.

Revision ID: 0007_participant_login_failure
Revises: 0006_export_job
Create Date: 2026-11-15
"""
from alembic import op

revision = '0007_participant_login_failure'
down_revision = '0006_export_job'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS participant_login_failure (
            id SERIAL PRIMARY KEY,
            participant INTEGER REFERENCES participant(id) ON DELETE CASCADE,
            ip VARCHAR(64),
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now()
        )""")
    op.execute('CREATE INDEX IF NOT EXISTS ix_participant_login_failure_participant ON participant_login_failure (participant)')
    op.execute('CREATE INDEX IF NOT EXISTS ix_participant_login_failure_ip ON participant_login_failure (ip)')
    op.execute('CREATE INDEX IF NOT EXISTS ix_participant_login_failure_created_at ON participant_login_failure (created_at)')


def downgrade():
    op.execute('DROP TABLE IF EXISTS participant_login_failure')
