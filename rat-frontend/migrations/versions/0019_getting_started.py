"""Getting-started help for researchers

user.show_guidance        assistant for new studies, page tour and tips (can be switched off in the account menu)
user.tour_done            the page tour was seen or skipped
user.prefers_blank_setup  new studies start empty instead of with the assistant
user.example_study_created the example study was created once (it does not come back after deleting it)
study.is_example          the example study (not counted in the usage statistics)

Accounts that exist already know RAT: for them the tour and the example study start as done (both can be
started from the account menu). New accounts get the defaults of app/models.py.

Revision ID: 0019_getting_started
Revises: 0018_collection_settings
Create Date: 2026-11-19
"""
from alembic import op

revision = '0019_getting_started'
down_revision = '0018_collection_settings'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE "user" ADD COLUMN IF NOT EXISTS show_guidance BOOLEAN NOT NULL DEFAULT true')
    op.execute('ALTER TABLE "user" ADD COLUMN IF NOT EXISTS prefers_blank_setup BOOLEAN NOT NULL DEFAULT false')
    # existing accounts: done; new accounts: not done
    op.execute('ALTER TABLE "user" ADD COLUMN IF NOT EXISTS tour_done BOOLEAN NOT NULL DEFAULT true')
    op.execute('ALTER TABLE "user" ALTER COLUMN tour_done SET DEFAULT false')
    op.execute('ALTER TABLE "user" ADD COLUMN IF NOT EXISTS example_study_created BOOLEAN NOT NULL DEFAULT true')
    op.execute('ALTER TABLE "user" ALTER COLUMN example_study_created SET DEFAULT false')
    op.execute('ALTER TABLE study ADD COLUMN IF NOT EXISTS is_example BOOLEAN DEFAULT false')


def downgrade():
    for column in ('show_guidance', 'prefers_blank_setup', 'tour_done', 'example_study_created'):
        op.execute(f'ALTER TABLE "user" DROP COLUMN IF EXISTS {column}')
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS is_example')
