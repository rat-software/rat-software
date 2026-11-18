"""E-mail when the collection or the classification of a study is finished

study.collection_notified_at / classification_notified_at: when the researchers were told
(app/utils/study_notifications.py, run by export_worker.py). Existing studies count as already
notified, so the update does not send a mail for every old finished study; a study that is still
running gets its mail when it is done (the worker clears the date while work is going on).

Revision ID: 0012_study_notifications
Revises: 0011_participant_quality_panels
Create Date: 2026-11-18
"""
from alembic import op

revision = '0012_study_notifications'
down_revision = '0011_participant_quality_panels'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS collection_notified_at TIMESTAMP')
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS classification_notified_at TIMESTAMP')
    op.execute('UPDATE study SET collection_notified_at = now() WHERE collection_notified_at IS NULL')
    op.execute('UPDATE study SET classification_notified_at = now() WHERE classification_notified_at IS NULL')


def downgrade():
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS classification_notified_at')
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS collection_notified_at')
