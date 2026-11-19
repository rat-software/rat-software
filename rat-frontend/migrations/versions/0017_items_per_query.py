"""Results per search query and participant

study.max_items_per_query: with whole search queries, each participant gets at most this many results of a
query (the ones with the fewest ratings, result types balanced). Empty or 0: all results of the query.

Revision ID: 0017_items_per_query
Revises: 0016_readability_text
Create Date: 2026-11-19
"""
from alembic import op

revision = '0017_items_per_query'
down_revision = '0016_readability_text'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS max_items_per_query INTEGER')


def downgrade():
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS max_items_per_query')
