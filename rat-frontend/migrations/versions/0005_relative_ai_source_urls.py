"""Exclude AI sources stored with relative URLs (browser extension < 2.2.1)

The extension stored some links of AI overviews exactly as written in the
page, e.g. "/s?tbm=map&gs_ri=maps&suggest=p" or "/maps/place/...". A
relative link in a result page always points to the search engine itself;
it is not a SERP element and not a cited source. Extension 2.2.1 no longer
captures such links.

Existing rows are kept for the record, marked as excluded and not scraped
(progress -1 with an explanation in error_code).

Revision ID: 0005_relative_ai_source_urls
Revises: 0004_study_deletion_status
Create Date: 2026-11-11
"""
from alembic import op

revision = '0005_relative_ai_source_urls'
down_revision = '0004_study_deletion_status'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE result_ai_source
           SET progress = -1,
               error_code = 'excluded: relative link (search-engine internal, not a SERP element)'
         WHERE url NOT LIKE 'http://%'
           AND url NOT LIKE 'https://%'
           AND url NOT LIKE '//%'
           AND url IS NOT NULL
    """)


def downgrade():
    pass  # data correction; nothing to undo
