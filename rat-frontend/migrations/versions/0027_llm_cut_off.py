"""LLM answers cut off at the answer length limit

classifier_indicator.cut_off_at   for LLM tasks: the answer length limit (max_tokens) an answer ran into in at
                                  least one attempt, NULL if it never did. The study page counts these answers,
                                  so researchers see when "Max. answer length (tokens)" is too small (before,
                                  this was only written to the backend log).

Revision ID: 0027_llm_cut_off
Revises: 0026_study_waves
Create Date: 2026-12-09
"""
from alembic import op

revision = '0027_llm_cut_off'
down_revision = '0026_study_waves'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE classifier_indicator ADD COLUMN IF NOT EXISTS cut_off_at INTEGER')


def downgrade():
    op.execute('ALTER TABLE classifier_indicator DROP COLUMN IF EXISTS cut_off_at')
