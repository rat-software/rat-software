"""Index all foreign key columns

PostgreSQL does not index foreign key columns automatically. Without an
index, deleting a parent row (e.g. a result) forces a full scan of every
referencing table (answer, classifier_result, result_source, ...) for each
deleted row. Deleting a large study took hours because of this; the same
indexes also speed up assessment and export queries.

The indexes are named ix_fk_<table>_<column>; migrations/env.py keeps
autogenerate from proposing to drop them.

Revision ID: 0003_foreign_key_indexes
Revises: 0002_qs_keyword_updated_at
Create Date: 2026-11-11
"""
from alembic import op

revision = '0003_foreign_key_indexes'
down_revision = '0002_qs_keyword_updated_at'
branch_labels = None
depends_on = None

FK_COLUMNS = [
    ('ai_segment_source', 'source_id'),
    ('answer', 'question'),
    ('answer', 'result'),
    ('answer', 'result_ai'),
    ('answer', 'result_ai_source'),
    ('answer', 'result_chatbot'),
    ('answer', 'result_image'),
    ('answer', 'result_serp'),
    ('classifier_indicator', 'classifier'),
    ('classifier_indicator', 'result_ai'),
    ('classifier_indicator', 'result_ai_source'),
    ('classifier_indicator', 'result_chatbot'),
    ('classifier_indicator', 'result_image'),
    ('classifier_result', 'classifier'),
    ('classifier_result', 'result'),
    ('classifier_result', 'result_ai'),
    ('classifier_result', 'result_ai_source'),
    ('classifier_result', 'result_chatbot'),
    ('classifier_result', 'result_image'),
    ('classifier_study', 'study'),
    ('option', 'question'),
    ('participant_study', 'study'),
    ('question_result', 'question'),
    ('question_result', 'result'),
    ('result', 'query'),
    ('result', 'scraper'),
    ('result', 'serp'),
    ('result_ai', 'query'),
    ('result_ai', 'scraper'),
    ('result_ai_segment', 'result_ai'),
    ('result_ai_source', 'query'),
    ('result_ai_source', 'result_ai'),
    ('result_ai_source', 'scraper'),
    ('result_ai_source', 'source'),
    ('result_chatbot', 'query'),
    ('result_chatbot', 'scraper'),
    ('result_image', 'query'),
    ('result_image', 'source'),
    ('result_source', 'result'),
    ('result_source', 'source'),
    ('scraper', 'query'),
    ('searchengine_study', 'study'),
    ('serp', 'scraper'),
    ('study_resulttype', 'study'),
    ('study_user', 'user'),
]


def _name(table, column):
    return f'ix_fk_{table}_{column}'


def upgrade():
    for table, column in FK_COLUMNS:
        op.execute(f'CREATE INDEX IF NOT EXISTS "{_name(table, column)}" ON "{table}" ("{column}")')


def downgrade():
    for table, column in FK_COLUMNS:
        op.execute(f'DROP INDEX IF EXISTS "{_name(table, column)}"')
