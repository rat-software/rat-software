"""How each source was captured

Anti-bot measures (e.g. Cloudflare challenges) make browser captures fail more
often. The scraper now records per source how it was captured, so that partial
and blocked captures are visible in the assessment view and in the export:

- capture_method: browser | http | extension
- capture_status: complete (HTML + screenshot) | partial (HTML only) |
                  blocked (anti-bot page, not archived) | failed

Existing successful sources are marked as complete browser captures.

Revision ID: 0008_source_capture
Revises: 0007_participant_login_failure
Create Date: 2026-11-15
"""
from alembic import op

revision = '0008_source_capture'
down_revision = '0007_participant_login_failure'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE source ADD COLUMN IF NOT EXISTS capture_method VARCHAR(30)')
    op.execute('ALTER TABLE source ADD COLUMN IF NOT EXISTS capture_status VARCHAR(20)')
    op.execute("""
        UPDATE source SET capture_method = 'browser', capture_status = 'complete'
        WHERE progress = 1 AND capture_status IS NULL""")


def downgrade():
    op.execute('ALTER TABLE source DROP COLUMN IF EXISTS capture_status')
    op.execute('ALTER TABLE source DROP COLUMN IF EXISTS capture_method')
