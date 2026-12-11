"""Service status reported by the backend servers

service_status: one row per service and backend server, e.g. ('query_sampler', 'backend-1', ok, detail).
The query sampler writes whether it is set up (Google Ads access in query_sampler/.env); the frontend offers
query sampler studies only while a backend reported it ready in the last hour (app/utils/services.py).
Another institution's RAT without Google Ads access then does not offer a function that never finishes.

Revision ID: 0030_service_status
Revises: 0029_page_retention
Create Date: 2026-12-11
"""
from alembic import op

revision = '0030_service_status'
down_revision = '0029_page_retention'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS service_status (
            service    VARCHAR(50)  NOT NULL,
            server     VARCHAR(120) NOT NULL,
            ok         BOOLEAN      NOT NULL DEFAULT FALSE,
            detail     TEXT,
            updated_at TIMESTAMP    NOT NULL,
            PRIMARY KEY (service, server)
        )
    """)


def downgrade():
    op.execute('DROP TABLE IF EXISTS service_status')
