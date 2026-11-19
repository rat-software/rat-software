"""How the results of a study were collected

study.collection_settings: JSON list of the different collection settings found in the uploaded extension
exports (export_manifest.json "collection": pauses, real clicks, imitating a person, proxies, switching the
proxy after a captcha, number of captchas ...). Shown in the methods record.

Revision ID: 0018_collection_settings
Revises: 0017_items_per_query
Create Date: 2026-11-19
"""
from alembic import op

revision = '0018_collection_settings'
down_revision = '0017_items_per_query'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS collection_settings TEXT')


def downgrade():
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS collection_settings')
