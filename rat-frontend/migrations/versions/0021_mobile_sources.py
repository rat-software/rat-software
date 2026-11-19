"""Mobile captures of result pages

source.device                     desktop / mobile: the device the backend emulated for this capture.
                                  Pages are reused only for the same device.
result_source.source_mobile       studies made for both devices: the phone capture next to the desktop one
result_ai_source.source_mobile    (source / source of the AI source). Participants on a phone see it.
answer.shown_device               the saved page the participant saw with this answer: desktop / mobile.
serp.device                       search results page collected by the extension as a phone (column "device").

Revision ID: 0021_mobile_sources
Revises: 0020_device
Create Date: 2026-11-19
"""
from alembic import op

revision = '0021_mobile_sources'
down_revision = '0020_device'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE source ADD COLUMN IF NOT EXISTS device VARCHAR(10) NOT NULL DEFAULT 'desktop'")
    for table in ('result_source', 'result_ai_source'):
        op.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS source_mobile INTEGER '
                   f'REFERENCES source(id) ON DELETE SET NULL')
    op.execute('ALTER TABLE answer ADD COLUMN IF NOT EXISTS shown_device VARCHAR(10)')
    op.execute("ALTER TABLE serp ADD COLUMN IF NOT EXISTS device VARCHAR(10) NOT NULL DEFAULT 'desktop'")


def downgrade():
    op.execute('ALTER TABLE answer DROP COLUMN IF EXISTS shown_device')
    op.execute('ALTER TABLE serp DROP COLUMN IF EXISTS device')
    for table in ('result_source', 'result_ai_source'):
        op.execute(f'ALTER TABLE {table} DROP COLUMN IF EXISTS source_mobile')
    op.execute('ALTER TABLE source DROP COLUMN IF EXISTS device')
