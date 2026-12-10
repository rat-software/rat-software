"""Retention of the saved result pages

study.pages_keep_until     the researchers extended the retention until this date (NULL: not extended)
study.pages_extended       how often the researchers extended it (they may once; super admins always)
study.pages_warned_at      the 30-day notice was mailed (no deletion without it)
study.pages_reminded_at    the 7-day reminder was mailed (no deletion without it)
study.pages_deleted_at     the saved pages were removed after the retention period

Saved result pages are removed STORAGE_RETENTION_MONTHS after the last saved page or answer of a study
(app/utils/page_retention.py). The result rows, answers and classifications are kept.

Revision ID: 0029_page_retention
Revises: 0028_affiliate_price_comparison
Create Date: 2026-12-10
"""
from alembic import op

revision = '0029_page_retention'
down_revision = '0028_affiliate_price_comparison'
branch_labels = None
depends_on = None

COLUMNS = [('pages_keep_until', 'TIMESTAMP'), ('pages_extended', 'INTEGER NOT NULL DEFAULT 0'),
           ('pages_warned_at', 'TIMESTAMP'), ('pages_reminded_at', 'TIMESTAMP'), ('pages_deleted_at', 'TIMESTAMP')]


def upgrade():
    for name, sql_type in COLUMNS:
        op.execute(f'ALTER TABLE study ADD COLUMN IF NOT EXISTS {name} {sql_type}')


def downgrade():
    for name, _ in COLUMNS:
        op.execute(f'ALTER TABLE study DROP COLUMN IF EXISTS {name}')
