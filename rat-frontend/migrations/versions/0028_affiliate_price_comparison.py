"""Affiliate links classifier: price comparison sites in the analysis dashboard

The affiliate links classifier now also tells whether a page itself is a price comparison site (indicator
price_comparison_site, e.g. idealo, billiger.de); its classifier.json shows that as a yes/no view on the analysis
page. flask classifier-register keeps the stored block in line with the file; this revision updates the block that
0025_classifier_dashboard stored, so existing installations show the view without registering again. A block that
was changed by hand is left alone.

Revision ID: 0028_affiliate_price_comparison
Revises: 0027_llm_cut_off
Create Date: 2026-12-09
"""
import json

from alembic import op
import sqlalchemy as sa

revision = '0028_affiliate_price_comparison'
down_revision = '0027_llm_cut_off'
branch_labels = None
depends_on = None

_RESULT = {'kind': 'count', 'label': 'Affiliate links per page',
           'yes_no': {'yes': 'with affiliate links', 'no': 'without affiliate links'},
           'groups': [[0, 0], [1, 1], [2, 5], [6, 20], [21, None]]}
_NETWORKS = {'key': 'affiliate_links_per_network', 'kind': 'counter', 'label': 'Affiliate networks',
             'strip_prefix': 'aff_link_', 'top': 10}
_TOP_DOMAINS = {'where': {'min': 1}, 'label': 'Top domains with affiliate links'}

# the block of 0025 and the new one (as in rat-backend/classifier/classifiers/affiliate_links/classifier.json;
# a test compares them)
OLD = {'result': _RESULT, 'indicators': [_NETWORKS], 'top_domains': _TOP_DOMAINS}
BLOCKS = {
    'affiliate_links': {
        'result': _RESULT,
        'indicators': [_NETWORKS,
                       {'key': 'price_comparison_site', 'kind': 'boolean', 'label': 'Price comparison sites',
                        'yes_no': {'yes': 'price comparison site', 'no': 'other page'}}],
        'top_domains': _TOP_DOMAINS,
    },
}


def stored(block):
    """As app/utils/classifier_dashboard.dumps() stores it (count and boolean views need no defaults)."""
    return json.dumps(json.loads(json.dumps(block)), sort_keys=True, ensure_ascii=False)


def upgrade():
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE classifier SET dashboard = :new WHERE name = 'affiliate_links' "
                         "AND (dashboard IS NULL OR dashboard = :old)"),
                 {'new': stored(BLOCKS['affiliate_links']), 'old': stored(OLD)})


def downgrade():
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE classifier SET dashboard = :old WHERE name = 'affiliate_links' AND dashboard = :new"),
                 {'new': stored(BLOCKS['affiliate_links']), 'old': stored(OLD)})
