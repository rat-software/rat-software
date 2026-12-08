"""Waves of a repeated data collection

study_wave   one row per wave of a study: its number, the first upload into it and, if the extension reports
             it, the start of the collection.
wave         (result, serp, result_ai, result_ai_source, result_chatbot, result_image) the wave an item belongs
             to. Everything that exists already is wave 1, so studies look and behave as before.

The import recognises results that are already in a study only within the same wave, so the same search
queries collected again (every week, every day ...) can be uploaded into the same study as a new wave.

Revision ID: 0026_study_waves
Revises: 0025_classifier_dashboard
Create Date: 2026-12-08
"""
from alembic import op

revision = '0026_study_waves'
down_revision = '0025_classifier_dashboard'
branch_labels = None
depends_on = None

TABLES = ('result', 'serp', 'result_ai', 'result_ai_source', 'result_chatbot', 'result_image')


def upgrade():
    for table in TABLES:
        op.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS wave INTEGER NOT NULL DEFAULT 1')
    op.execute('CREATE INDEX IF NOT EXISTS ix_result_study_wave ON result (study, wave)')
    op.execute('''
        CREATE TABLE IF NOT EXISTS study_wave (
            id SERIAL PRIMARY KEY,
            study INTEGER NOT NULL REFERENCES study(id) ON DELETE CASCADE,
            number INTEGER NOT NULL,
            created_at TIMESTAMP,
            collected_at TIMESTAMP,
            CONSTRAINT uq_study_wave_number UNIQUE (study, number)
        )''')
    op.execute('CREATE INDEX IF NOT EXISTS ix_study_wave_study ON study_wave (study)')


def downgrade():
    op.execute('DROP TABLE IF EXISTS study_wave')
    op.execute('DROP INDEX IF EXISTS ix_result_study_wave')
    for table in TABLES:
        op.execute(f'ALTER TABLE {table} DROP COLUMN IF EXISTS wave')
