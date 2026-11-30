"""Result pages in the version of the search device

Before, study.device ("Made for": desktop / mobile / mixed) decided both which screen participants use and which
version of every result page was saved: in a desktop study a result of a phone search ("Google (mobile)") got a
desktop page, and classifiers read that. Now the two are separate:

study.page_device         which version of the result pages is saved:
                          search  the version of the device the result was found with (new studies)
                          desktop / mobile  always this version
                          both    both versions; the one of the search device is the main capture (classifiers)
result.device             device of the search the result comes from: desktop / mobile
result_ai.device          (extension column "device", else an engine name with "(mobile)")
result_ai_source.device

Existing studies keep what they did: desktop -> desktop, mobile -> mobile, mixed -> both.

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
    op.execute("ALTER TABLE study ADD COLUMN IF NOT EXISTS page_device VARCHAR(10) NOT NULL DEFAULT 'search'")
    op.execute("UPDATE study SET page_device = CASE COALESCE(device, 'desktop') WHEN 'mobile' THEN 'mobile' "
               "WHEN 'mixed' THEN 'both' ELSE 'desktop' END")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS device VARCHAR(10) NOT NULL DEFAULT 'desktop'")
        op.execute(f"UPDATE {table} SET device = 'mobile' WHERE engine_text ILIKE '%(mobile)%'")
    op.execute("UPDATE result SET device = 'mobile' FROM serp WHERE result.serp = serp.id AND serp.device = 'mobile'")


def downgrade():
    for table in TABLES:
        op.execute(f'ALTER TABLE {table} DROP COLUMN IF EXISTS device')
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS page_device')
