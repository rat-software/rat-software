"""Participant quality, panel links and a target number of ratings per item

participant
  external_id / external_source   id from a panel (Prolific, other) given in the invitation link;
                                   the same panel id joining again continues as the same participant
  url_params                       all parameters of the invitation link (JSON), for the export
  excluded / exclusion_reason      researcher excluded the participant (quality); their answers stay
                                   in the database, are marked in the export and do not count for
                                   balancing, agreement or the ratings-per-item target
study
  panel_completion_url             where participants are sent at the end (e.g. Prolific completion URL)
  ratings_per_item                 stop assigning an item once it has this many ratings (empty: no limit)

Revision ID: 0011_participant_quality_panels
Revises: 0010_log_entry
Create Date: 2026-11-18
"""
from alembic import op

revision = '0011_participant_quality_panels'
down_revision = '0010_log_entry'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE participant ADD COLUMN IF NOT EXISTS external_id VARCHAR(255)')
    op.execute('ALTER TABLE participant ADD COLUMN IF NOT EXISTS external_source VARCHAR(50)')
    op.execute('ALTER TABLE participant ADD COLUMN IF NOT EXISTS url_params TEXT')
    op.execute('ALTER TABLE participant ADD COLUMN IF NOT EXISTS excluded BOOLEAN NOT NULL DEFAULT FALSE')
    op.execute('ALTER TABLE participant ADD COLUMN IF NOT EXISTS exclusion_reason VARCHAR(255)')
    op.execute('CREATE INDEX IF NOT EXISTS ix_participant_external_id ON participant (external_id)')
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS panel_completion_url TEXT')
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS ratings_per_item INTEGER')


def downgrade():
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS ratings_per_item')
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS panel_completion_url')
    op.execute('DROP INDEX IF EXISTS ix_participant_external_id')
    for col in ('exclusion_reason', 'excluded', 'url_params', 'external_source', 'external_id'):
        op.execute(f'ALTER TABLE participant DROP COLUMN IF EXISTS {col}')
