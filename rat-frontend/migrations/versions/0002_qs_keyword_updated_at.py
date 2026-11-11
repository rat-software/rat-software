"""Add qs_keyword.updated_at; database default for study.global_duplicate_filtering

- qs_keyword.updated_at is written by the query sampler (db.py) but was
  missing in install-database/rat-db-install.sql.
- study.global_duplicate_filtering gets DEFAULT false in the database, so
  rows inserted by other tools than the Flask app get a value.

Both statements are idempotent, because existing databases were updated
by hand before migrations were versioned.

Revision ID: 0002_qs_keyword_updated_at
Revises: 0001_baseline
Create Date: 2026-11-11
"""
from alembic import op

revision = '0002_qs_keyword_updated_at'
down_revision = '0001_baseline'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE qs_keyword ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITHOUT TIME ZONE")
    op.execute("ALTER TABLE study ALTER COLUMN global_duplicate_filtering SET DEFAULT false")


def downgrade():
    op.execute("ALTER TABLE study ALTER COLUMN global_duplicate_filtering DROP DEFAULT")
    op.execute("ALTER TABLE qs_keyword DROP COLUMN IF EXISTS updated_at")
