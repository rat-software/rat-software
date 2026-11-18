"""Own wording of the participant pages per study

study.participant_texts: JSON {English text: text of this study}; overrides the built-in language
(app/utils/i18n.py), so studies can correct a template or use any language.

Revision ID: 0014_participant_texts
Revises: 0013_participant_language
Create Date: 2026-11-18
"""
from alembic import op

revision = '0014_participant_texts'
down_revision = '0013_participant_language'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS participant_texts TEXT')


def downgrade():
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS participant_texts')
