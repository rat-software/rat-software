"""Studies with classifiers save their result pages: no Live Link mode in "Automatic Classification" and "Hybrid"

New studies start with Live Link mode on. In "Automatic Classification" its switch is hidden and was not saved,
so such studies kept Live Link mode and the backend never saved a page for their classifiers. Classifiers need
saved pages: Live Link mode is switched off for classification studies, and for hybrid studies nobody has
assessed yet (in a running hybrid study participants would suddenly see saved copies instead of live websites;
the app switches it off there when the settings are saved next, see the study page).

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
    op.execute("UPDATE study SET live_link_mode = FALSE WHERE study_mode = 'hybrid' AND live_link_mode "
               "AND NOT EXISTS (SELECT 1 FROM answer a WHERE a.study = study.id AND a.status = 1)")


def downgrade():
    # which studies had the switch on cannot be told apart afterwards; nothing to undo
    pass
