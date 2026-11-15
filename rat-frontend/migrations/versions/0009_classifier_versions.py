"""Score version of classifier results, attempts of LLM tasks

- classifier_result.version: version of the scoring rules a value was computed
  with (SEO and GEO score 2 corrected rule errors; older results stay at NULL =
  version 1 and can be recomputed with "flask reclassify").
- classifier_indicator.retry_count: an LLM task that failed (API error,
  timeout, invalid answer) is retried up to three times instead of never.

Revision ID: 0009_classifier_versions
Revises: 0008_source_capture
Create Date: 2026-11-15
"""
from alembic import op

revision = '0009_classifier_versions'
down_revision = '0008_source_capture'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE classifier_result ADD COLUMN IF NOT EXISTS version VARCHAR(20)')
    op.execute('ALTER TABLE classifier_indicator ADD COLUMN IF NOT EXISTS retry_count INTEGER DEFAULT 0')


def downgrade():
    op.execute('ALTER TABLE classifier_indicator DROP COLUMN IF EXISTS retry_count')
    op.execute('ALTER TABLE classifier_result DROP COLUMN IF EXISTS version')
