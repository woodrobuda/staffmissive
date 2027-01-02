"""condition pathway: observations, protocol definitions, flags, releases

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

import staffmissive.db

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "protocol_definitions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("definition_yaml", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", staffmissive.db.UTCDateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "key", "version", name="uq_protocol_org_key_version"),
    )
    with op.batch_alter_table("protocol_definitions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_protocol_definitions_organization_id"), ["organization_id"], unique=False)

    op.create_table(
        "observations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("patient_id", sa.String(length=80), nullable=False),
        sa.Column("code_system", sa.String(length=60), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("display", sa.String(length=120), nullable=False),
        sa.Column("unit", sa.String(length=30), nullable=False),
        sa.Column("value_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("effective_at", staffmissive.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source_system", sa.String(length=80), nullable=False),
        sa.Column("source_record_id", sa.String(length=120), nullable=False),
        sa.Column("released_at", staffmissive.db.UTCDateTime(timezone=True), nullable=True),
        sa.Column("released_by", sa.String(length=80), nullable=True),
        sa.Column("correlation_id", sa.String(length=80), nullable=True),
        sa.Column("created_at", staffmissive.db.UTCDateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status in ('final','amended','corrected','cancelled','entered-in-error')", name="ck_obs_status"
        ),
        sa.ForeignKeyConstraint(["patient_id"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "source_system", "source_record_id", name="uq_obs_source"),
    )
    with op.batch_alter_table("observations", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_observations_organization_id"), ["organization_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_observations_patient_id"), ["patient_id"], unique=False)
        batch_op.create_index("ix_obs_patient_code_time", ["patient_id", "code", "effective_at"], unique=False)

    op.create_table(
        "condition_flags",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("patient_id", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("parent_flag_id", sa.Integer(), nullable=True),
        sa.Column("code_system", sa.String(length=60), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("display", sa.String(length=120), nullable=False),
        sa.Column("origin", sa.String(length=20), nullable=False),
        sa.Column("protocol_key", sa.String(length=80), nullable=False),
        sa.Column("protocol_version", sa.Integer(), nullable=False),
        sa.Column("protocol_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=14), nullable=False),
        sa.Column("proposed_by", sa.String(length=80), nullable=False),
        sa.Column("reviewed_by", sa.String(length=80), nullable=True),
        sa.Column("reviewed_at", staffmissive.db.UTCDateTime(timezone=True), nullable=True),
        sa.Column("reason_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("correlation_id", sa.String(length=80), nullable=False),
        sa.Column("idempotency_key", sa.String(length=120), nullable=False),
        sa.Column("proposal_json", sa.Text(), nullable=False),
        sa.Column("created_at", staffmissive.db.UTCDateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind in ('condition','complication_signal')", name="ck_flag_kind"),
        sa.CheckConstraint("origin in ('rule','clinician')", name="ck_flag_origin"),
        sa.CheckConstraint(
            "status in ('proposed','under_review','confirmed','dismissed','superseded')", name="ck_flag_status"
        ),
        sa.ForeignKeyConstraint(["parent_flag_id"], ["condition_flags.id"]),
        sa.ForeignKeyConstraint(["patient_id"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_flag_idem"),
    )
    with op.batch_alter_table("condition_flags", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_condition_flags_organization_id"), ["organization_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_condition_flags_patient_id"), ["patient_id"], unique=False)

    op.create_table(
        "condition_flag_evidence",
        sa.Column("flag_id", sa.Integer(), nullable=False),
        sa.Column("observation_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.CheckConstraint("role in ('supporting','contradicting')", name="ck_flag_evidence_role"),
        sa.ForeignKeyConstraint(["flag_id"], ["condition_flags.id"]),
        sa.ForeignKeyConstraint(["observation_id"], ["observations.id"]),
        sa.PrimaryKeyConstraint("flag_id", "observation_id"),
    )

    op.create_table(
        "pathway_releases",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("patient_id", sa.String(length=80), nullable=False),
        sa.Column("flag_id", sa.Integer(), nullable=False),
        sa.Column("released_by", sa.String(length=80), nullable=False),
        sa.Column("message_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("observation_ids", sa.Text(), nullable=False),
        sa.Column("education_assignment_ids", sa.Text(), nullable=False),
        sa.Column("created_at", staffmissive.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column("first_viewed_at", staffmissive.db.UTCDateTime(timezone=True), nullable=True),
        sa.Column("view_count", sa.Integer(), nullable=False),
        sa.Column("correlation_id", sa.String(length=80), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.CheckConstraint("channel in ('staffmissive','external')", name="ck_release_channel"),
        sa.ForeignKeyConstraint(["flag_id"], ["condition_flags.id"]),
        sa.ForeignKeyConstraint(["patient_id"], ["people.id"]),
        sa.ForeignKeyConstraint(["released_by"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("pathway_releases", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_pathway_releases_organization_id"), ["organization_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_pathway_releases_patient_id"), ["patient_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("pathway_releases", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_pathway_releases_patient_id"))
        batch_op.drop_index(batch_op.f("ix_pathway_releases_organization_id"))
    op.drop_table("pathway_releases")
    op.drop_table("condition_flag_evidence")
    with op.batch_alter_table("condition_flags", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_condition_flags_patient_id"))
        batch_op.drop_index(batch_op.f("ix_condition_flags_organization_id"))
    op.drop_table("condition_flags")
    with op.batch_alter_table("observations", schema=None) as batch_op:
        batch_op.drop_index("ix_obs_patient_code_time")
        batch_op.drop_index(batch_op.f("ix_observations_patient_id"))
        batch_op.drop_index(batch_op.f("ix_observations_organization_id"))
    op.drop_table("observations")
    with op.batch_alter_table("protocol_definitions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_protocol_definitions_organization_id"))
    op.drop_table("protocol_definitions")
