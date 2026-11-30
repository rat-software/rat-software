"""One version of every result page: the device of the search

Before, study.device ("Made for": desktop / mobile / mixed) decided both the participants' device and the version of
every saved result page; "mixed" saved two versions and showed the one that fits the screen. That could be set so
that a result of a phone search was assessed and classified as a desktop page. Now there is one rule:

- every result page is saved in the version of the device it was found with (the extension's 💻 / 📱):
  result.device, result_ai.device, result_ai_source.device (from the extension's column "device", else an engine
  name with "(mobile)"; backfilled here, also from serp.device)
- participants take part on a computer or tablet; phones get a page with the link to copy (views/participant.py)

Removed: study.device, the second capture (result_source.source_mobile, result_ai_source.source_mobile).
answer.shown_device stays: it records whether a saved copy or the live website was on the screen.

Revision ID: 0023_page_device
Revises: 0022_classification_saved_pages
Create Date: 2026-11-30
"""
from alembic import op

revision = '0023_page_device'
down_revision = '0022_classification_saved_pages'
branch_labels = None
depends_on = None

TABLES = ('result', 'result_ai', 'result_ai_source')


def upgrade():
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS device VARCHAR(10) NOT NULL DEFAULT 'desktop'")
        op.execute(f"UPDATE {table} SET device = 'mobile' WHERE engine_text ILIKE '%(mobile)%'")
    op.execute("UPDATE result SET device = 'mobile' FROM serp WHERE result.serp = serp.id AND serp.device = 'mobile'")
    for table in ('result_source', 'result_ai_source'):
        op.execute(f'ALTER TABLE {table} DROP COLUMN IF EXISTS source_mobile')
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS device')


def downgrade():
    op.execute("ALTER TABLE study ADD COLUMN IF NOT EXISTS device VARCHAR(10) NOT NULL DEFAULT 'desktop'")
    for table in ('result_source', 'result_ai_source'):
        op.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS source_mobile INTEGER '
                   f'REFERENCES source(id) ON DELETE SET NULL')
    for table in TABLES:
        op.execute(f'ALTER TABLE {table} DROP COLUMN IF EXISTS device')
