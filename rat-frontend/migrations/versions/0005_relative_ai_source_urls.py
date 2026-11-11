"""Fix AI sources stored with relative URLs (browser extension < 2.2.1)

The extension stored some links of AI overviews exactly as written in the
page, e.g. "/s?tbm=map&gs_ri=maps&suggest=p". The scraper skipped them
("FAST FAIL: Invalid URL format").

- Google-internal map links ("/s?tbm=map", "gs_ri=maps") are not cited
  sources; extension 2.2.1 excludes them. Existing rows are kept for the
  record but marked as excluded and not scraped.
- Any other relative link is completed with the Google host of the other
  sources of the same AI overview (fallback https://www.google.com) and
  queued for scraping again.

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
               error_code = 'excluded: Google-internal map link, not a cited source'
         WHERE url LIKE '/%'
           AND (url LIKE '%tbm=map%' OR url LIKE '%gs_ri=maps%')
    """)
    op.execute("""
        UPDATE result_ai_source ras
           SET url = COALESCE(
                   (SELECT substring(o.url FROM '^(https?://[^/]+)')
                      FROM result_ai_source o
                     WHERE o.result_ai = ras.result_ai AND o.url ~ '^https?://[^/]*google\\.'
                     LIMIT 1),
                   'https://www.google.com') || ras.url,
               progress = 0, counter = 0, error_code = NULL
         WHERE ras.url LIKE '/%'
           AND ras.url NOT LIKE '%tbm=map%' AND ras.url NOT LIKE '%gs_ri=maps%'
    """)


def downgrade():
    pass  # data correction; nothing to undo
