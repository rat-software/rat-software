"""Deletion status for studies deleted in the background

Very large studies are deleted in the background in several steps. These
columns let every web worker show the progress and resume an interrupted
deletion:

- deletion_started_at:   set when the deletion starts (NULL = not being deleted)
- deletion_heartbeat_at: updated after every step; an old value means the
                         deletion was interrupted (e.g. server restart)
- deletion_total:        number of rows at the start, for the progress bar
- deletion_error:        last error message, if a step failed

Revision ID: 0004_study_deletion_status
Revises: 0003_foreign_key_indexes
Create Date: 2026-11-11
"""
from alembic import op

revision = '0004_study_deletion_status'
down_revision = '0003_foreign_key_indexes'
branch_labels = None
depends_on = None

COLUMNS = [
    ('deletion_started_at', 'TIMESTAMP WITHOUT TIME ZONE'),
    ('deletion_heartbeat_at', 'TIMESTAMP WITHOUT TIME ZONE'),
    ('deletion_total', 'BIGINT'),
    ('deletion_error', 'TEXT'),
]


def upgrade():
    for name, col_type in COLUMNS:
        op.execute(f'ALTER TABLE study ADD COLUMN IF NOT EXISTS {name} {col_type}')


def downgrade():
    for name, _ in COLUMNS:
        op.execute(f'ALTER TABLE study DROP COLUMN IF EXISTS {name}')
