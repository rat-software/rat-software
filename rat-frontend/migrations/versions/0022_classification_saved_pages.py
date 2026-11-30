"""Studies in the scenario "Automatic Classification" save their result pages

New studies start with Live Link mode on. In "Automatic Classification" its switch is hidden and was not saved,
so such studies kept Live Link mode and the backend never saved a page for their classifiers. Classifiers need
saved pages: Live Link mode is switched off for these studies (the app now does so when the settings are saved).

Revision ID: 0022_classification_saved_pages
Revises: 0021_mobile_sources
Create Date: 2026-11-30
"""
from alembic import op

revision = '0022_classification_saved_pages'
down_revision = '0021_mobile_sources'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("UPDATE study SET live_link_mode = FALSE WHERE study_mode = 'algorithmic' AND live_link_mode")


def downgrade():
    # which studies had the switch on cannot be told apart afterwards; nothing to undo
    pass
