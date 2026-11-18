"""Language of the participant pages, consent before taking part

study.participant_language   en / de: fixed texts of the participant pages (app/utils/i18n.py)
study.consent_text           optional: participants must agree to it before they answer anything
participant.consent_at       when the participant agreed (shown in the export)

Revision ID: 0013_participant_language
Revises: 0012_study_notifications
Create Date: 2026-11-18
"""
from alembic import op

revision = '0013_participant_language'
down_revision = '0012_study_notifications'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE study ADD COLUMN IF NOT EXISTS participant_language VARCHAR(5) NOT NULL DEFAULT 'en'")
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS consent_text TEXT')
    op.execute('ALTER TABLE participant ADD COLUMN IF NOT EXISTS consent_at TIMESTAMP')


def downgrade():
    op.execute('ALTER TABLE participant DROP COLUMN IF EXISTS consent_at')
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS consent_text')
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS participant_language')
