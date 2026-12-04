"""Classifier "Affiliate Links" (rat-backend/classifier/classifiers/affiliate_links)

Adds the classifier and its result types (organic results and AI sources) where they are missing: on the server,
in a fresh test copy and in every other database. A database that already has a classifier with the name
affiliate_links keeps it as it is (its id, texts and result types); only missing result types are added.
The id comes from the classifier sequence, which is first moved past the highest id in use (ids of earlier
classifiers were partly written by hand).

Revision ID: 0024_affiliate_links_classifier
Revises: 0023_page_device
Create Date: 2026-12-04
"""
from alembic import op
import sqlalchemy as sa

revision = '0024_affiliate_links_classifier'
down_revision = '0023_page_device'
branch_labels = None
depends_on = None

NAME = 'affiliate_links'
DISPLAY_NAME = 'Affiliate Links: Extract the number of affiliate links from a search result.'
DESCRIPTION = ('This classifier can be used to identify affiliate links in URLs. The classifier returns the total '
               'number of affiliate links found.')
RESULT_TYPES = ('Organic', 'AI Sources')


def upgrade():
    conn = op.get_bind()
    exists = conn.execute(sa.text('SELECT id FROM classifier WHERE name = :n'), {'n': NAME}).scalar()
    if exists is None:
        if conn.dialect.name == 'postgresql':
            conn.execute(sa.text(
                "SELECT setval(pg_get_serial_sequence('classifier', 'id'), "
                "GREATEST((SELECT COALESCE(max(id), 0) FROM classifier), 1))"))
        conn.execute(sa.text(
            'INSERT INTO classifier (name, display_name, display, description, description_url) '
            'VALUES (:n, :d, TRUE, :desc, :url)'),
            {'n': NAME, 'd': DISPLAY_NAME, 'desc': DESCRIPTION, 'url': None})
    cid = conn.execute(sa.text('SELECT id FROM classifier WHERE name = :n'), {'n': NAME}).scalar()
    for rt_name in RESULT_TYPES:
        rt = conn.execute(sa.text('SELECT id FROM resulttype WHERE name = :n'), {'n': rt_name}).scalar()
        if rt is None:
            continue
        linked = conn.execute(sa.text('SELECT 1 FROM classifier_resulttype WHERE classifier = :c AND resulttype = :r'),
                              {'c': cid, 'r': rt}).scalar()
        if not linked:
            conn.execute(sa.text('INSERT INTO classifier_resulttype (classifier, resulttype) VALUES (:c, :r)'),
                         {'c': cid, 'r': rt})


def downgrade():
    # removes the classifier only if no study uses it and it has no results (a study's values are never deleted here)
    conn = op.get_bind()
    cid = conn.execute(sa.text('SELECT id FROM classifier WHERE name = :n'), {'n': NAME}).scalar()
    if cid is None:
        return
    used = conn.execute(sa.text(
        'SELECT (SELECT count(*) FROM classifier_study WHERE classifier = :c) + '
        '(SELECT count(*) FROM classifier_result WHERE classifier = :c) + '
        '(SELECT count(*) FROM classifier_indicator WHERE classifier = :c)'), {'c': cid}).scalar()
    if used:
        return
    conn.execute(sa.text('DELETE FROM classifier_resulttype WHERE classifier = :c'), {'c': cid})
    conn.execute(sa.text('DELETE FROM classifier WHERE id = :c'), {'c': cid})
