"""How the analysis dashboard shows a classifier

classifier.dashboard  the "dashboard" block of the classifier's classifier.json as JSON text: what its value is
                      (score, count, ...), which indicators get a view of their own and which results
                      get a top domains card (e.g. pages with affiliate links)
                      (app/utils/classifier_dashboard.py). flask classifier-register keeps it in line with the file;
                      this revision fills it for the classifiers that come with RAT, where it is still empty, so the
                      dashboard is right without registering them again. Empty: the dashboard infers the kind.

Revision ID: 0025_classifier_dashboard
Revises: 0024_affiliate_links_classifier
Create Date: 2026-12-08
"""
import json

from alembic import op
import sqlalchemy as sa

revision = '0025_classifier_dashboard'
down_revision = '0024_affiliate_links_classifier'
branch_labels = None
depends_on = None

# the same blocks as in rat-backend/classifier/classifiers/<name>/classifier.json (a test compares them)
BLOCKS = {
    'readability_score': {
        'result': {'kind': 'score', 'label': 'Flesch Reading Ease (0 = very hard, 100 = very easy)'},
    },
    'seo_score': {
        'result': {'kind': 'score', 'label': 'SEO score (0-100)'},
    },
    'geo_score': {
        'result': {'kind': 'score', 'label': 'GEO score (0-100)'},
    },
    'affiliate_links': {
        'result': {'kind': 'count', 'label': 'Affiliate links per page',
                   'yes_no': {'yes': 'with affiliate links', 'no': 'without affiliate links'},
                   'groups': [[0, 0], [1, 1], [2, 5], [6, 20], [21, None]]},
        'indicators': [{'key': 'affiliate_links_per_network', 'kind': 'counter', 'label': 'Affiliate networks',
                        'strip_prefix': 'aff_link_', 'top': 10}],
        'top_domains': {'where': {'min': 1}, 'label': 'Top domains with affiliate links'},
    },
}


def stored(block):
    """As app/utils/classifier_dashboard.dumps() stores it after validate() (defaults filled in)."""
    block = json.loads(json.dumps(block))
    result = block.get('result')
    if result and result['kind'] == 'score':
        result.setdefault('min', 0)
        result.setdefault('max', 100)
        result.setdefault('bins', 5)
    return json.dumps(block, sort_keys=True, ensure_ascii=False)


def upgrade():
    op.execute('ALTER TABLE classifier ADD COLUMN IF NOT EXISTS dashboard TEXT')
    conn = op.get_bind()
    for name, block in BLOCKS.items():
        conn.execute(sa.text('UPDATE classifier SET dashboard = :d WHERE name = :n AND dashboard IS NULL'),
                     {'d': stored(block), 'n': name})


def downgrade():
    op.execute('ALTER TABLE classifier DROP COLUMN IF EXISTS dashboard')
