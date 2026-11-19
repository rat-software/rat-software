"""Correct description of the readability classifier

The text said "various readability formulas and the average reading time"; the classifier calculates the
Flesch Reading Ease (German adaptation by Amstad for German pages), English and German pages with 100+ words.

Revision ID: 0016_readability_text
Revises: 0015_participant_title
Create Date: 2026-11-19
"""
from alembic import op

revision = '0016_readability_text'
down_revision = '0015_participant_title'
branch_labels = None
depends_on = None

OLD = ("It uses various readability formulas and the average reading time to calculate a score between 0 and 100, which assesses the overall readability of the text.")
NEW = ("It calculates the Flesch Reading Ease of the main text of the page (German texts with the German adaptation by Amstad), from 0 (very hard) to 100 (very easy). Only English and German pages with at least 100 words are scored.")


def upgrade():
    op.execute("UPDATE classifier SET description = replace(description, '" + OLD + "', '" + NEW + "') "
               "WHERE name = 'readability_score'")


def downgrade():
    op.execute("UPDATE classifier SET description = replace(description, '" + NEW + "', '" + OLD + "') "
               "WHERE name = 'readability_score'")
