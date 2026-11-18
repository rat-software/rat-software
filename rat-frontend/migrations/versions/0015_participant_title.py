"""Title of the study for participants

study.participant_title: shown on the participant pages instead of the (internal) study name.

Revision ID: 0015_participant_title
Revises: 0014_participant_texts
Create Date: 2026-11-18
"""
from alembic import op

revision = '0015_participant_title'
down_revision = '0014_participant_texts'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS participant_title VARCHAR(255)')


def downgrade():
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS participant_title')
