"""ai staff assist: per-patient AI preference

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("people") as b:
        b.add_column(sa.Column("ai_assist_allowed", sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("people") as b:
        b.drop_column("ai_assist_allowed")
