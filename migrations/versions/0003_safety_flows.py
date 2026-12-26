"""safety flows: care status, survey progress, staff alerts, reminders, patient notices, result review

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-01 22:00:00
"""

import sqlalchemy as sa
from alembic import op

import staffmissive.db

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TS = staffmissive.db.UTCDateTime(timezone=True)


def upgrade() -> None:
    with op.batch_alter_table("people", schema=None) as b:
        b.add_column(sa.Column("care_status", sa.String(length=20), server_default="active", nullable=False))
        b.add_column(sa.Column("care_status_changed_at", TS, nullable=True))
        b.create_check_constraint("ck_people_care_status", "care_status in ('active','discharged','deceased')")
    with op.batch_alter_table("instruments", schema=None) as b:
        b.add_column(sa.Column("scoring", sa.String(length=20), nullable=True))
    with op.batch_alter_table("responses", schema=None) as b:
        b.add_column(sa.Column("reviewed_by", sa.String(length=80), nullable=True))
        b.add_column(sa.Column("reviewed_at", TS, nullable=True))

    op.create_table(
        "survey_progress",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("assignment_id", sa.Integer(), nullable=False),
        sa.Column("answers_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("answered_count", sa.Integer(), nullable=False),
        sa.Column("last_item", sa.String(length=40), nullable=True),
        sa.Column("updated_at", TS, nullable=False),
        sa.ForeignKeyConstraint(["assignment_id"], ["assignments.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("assignment_id"),
    )
    op.create_table(
        "care_alerts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("priority", sa.String(length=10), nullable=False),
        sa.Column("patient_id", sa.String(length=80), nullable=True),
        sa.Column("recipient_id", sa.String(length=80), nullable=False),
        sa.Column("ref", sa.String(length=120), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("acknowledged_by", sa.String(length=80), nullable=True),
        sa.Column("acknowledged_at", TS, nullable=True),
        sa.CheckConstraint("priority in ('normal','high','urgent')", name="ck_care_alert_priority"),
        sa.ForeignKeyConstraint(["patient_id"], ["people.id"]),
        sa.ForeignKeyConstraint(["recipient_id"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "ref", "recipient_id", name="uq_care_alert_ref"),
    )
    with op.batch_alter_table("care_alerts", schema=None) as b:
        b.create_index(b.f("ix_care_alerts_organization_id"), ["organization_id"], unique=False)
        b.create_index(b.f("ix_care_alerts_recipient_id"), ["recipient_id"], unique=False)
    op.create_table(
        "reminders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("patient_id", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("ref", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.CheckConstraint("status in ('queued','sent','cancelled')", name="ck_reminder_status"),
        sa.ForeignKeyConstraint(["patient_id"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "ref", name="uq_reminder_ref"),
    )
    with op.batch_alter_table("reminders", schema=None) as b:
        b.create_index(b.f("ix_reminders_patient_id"), ["patient_id"], unique=False)
    op.create_table(
        "patient_notices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("organization_id", sa.String(length=80), nullable=False),
        sa.Column("patient_id", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["people.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("patient_notices", schema=None) as b:
        b.create_index(b.f("ix_patient_notices_patient_id"), ["patient_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("patient_notices", schema=None) as b:
        b.drop_index(b.f("ix_patient_notices_patient_id"))
    op.drop_table("patient_notices")
    with op.batch_alter_table("reminders", schema=None) as b:
        b.drop_index(b.f("ix_reminders_patient_id"))
    op.drop_table("reminders")
    with op.batch_alter_table("care_alerts", schema=None) as b:
        b.drop_index(b.f("ix_care_alerts_recipient_id"))
        b.drop_index(b.f("ix_care_alerts_organization_id"))
    op.drop_table("care_alerts")
    op.drop_table("survey_progress")
    with op.batch_alter_table("responses", schema=None) as b:
        b.drop_column("reviewed_at")
        b.drop_column("reviewed_by")
    with op.batch_alter_table("instruments", schema=None) as b:
        b.drop_column("scoring")
    with op.batch_alter_table("people", schema=None) as b:
        b.drop_constraint("ck_people_care_status", type_="check")
        b.drop_column("care_status_changed_at")
        b.drop_column("care_status")
