"""org configuration records and least-privilege staff roles

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-01 21:30:00
"""

import sqlalchemy as sa
from alembic import op

import staffmissive.db

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NEW_ROLES = "role in ('provider','nurse','front_desk','patient','admin')"
OLD_ROLES = "role in ('provider','patient','admin')"


def upgrade() -> None:
    with op.batch_alter_table("people", schema=None) as batch_op:
        batch_op.drop_constraint("ck_people_role", type_="check")
        batch_op.create_check_constraint("ck_people_role", NEW_ROLES)

    op.create_table(
        "org_configurations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("settings_json", sa.Text(), nullable=False),
        sa.Column("settings_sha256", sa.String(length=64), nullable=False),
        sa.Column("accepted_by", sa.String(length=80), nullable=False),
        sa.Column("accepted_by_name", sa.String(length=200), nullable=False),
        sa.Column("accepted_by_title", sa.String(length=200), nullable=False),
        sa.Column("accepted_at", staffmissive.db.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["accepted_by"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "version", name="uq_org_config_version"),
    )
    with op.batch_alter_table("org_configurations", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_org_configurations_organization_id"), ["organization_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("org_configurations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_org_configurations_organization_id"))
    op.drop_table("org_configurations")
    # Staff in roles that did not exist before must be removed or remapped before downgrading.
    with op.batch_alter_table("people", schema=None) as batch_op:
        batch_op.drop_constraint("ck_people_role", type_="check")
        batch_op.create_check_constraint("ck_people_role", OLD_ROLES)
