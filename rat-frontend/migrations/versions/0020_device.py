"""Device of a study, screen width of participants

study.device              desktop / mobile / mixed: the device the study is made for. Desktop studies ask
                          participants on a phone to use a larger screen.
participant.screen_width  width of the browser window (CSS pixels) at the first answer: export, participants
                          page, quality hint "small screen" in desktop studies.

Revision ID: 0020_device
Revises: 0019_getting_started
Create Date: 2026-11-19
"""
from alembic import op

revision = '0020_device'
down_revision = '0019_getting_started'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE study ADD COLUMN IF NOT EXISTS device VARCHAR(10) NOT NULL DEFAULT 'desktop'")
    op.execute('ALTER TABLE participant ADD COLUMN IF NOT EXISTS screen_width INTEGER')


def downgrade():
    op.execute('ALTER TABLE study DROP COLUMN IF EXISTS device')
    op.execute('ALTER TABLE participant DROP COLUMN IF EXISTS screen_width')
