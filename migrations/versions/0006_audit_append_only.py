"""audit append-only: DB-level protection of the audit chain (FIND-20261101-001)

Revision ID: 0006
Revises: 0005

Mirrors guidopress's migration 0001:

* If the least-privilege runtime role ``staffmissive_app`` exists (created by
  ``deploy/postgres/init/01-roles.sh`` or by CI), grant it DML on the schema but only
  SELECT/INSERT on ``audit_events``, and REVOKE UPDATE/DELETE/TRUNCATE there.
  Default privileges give the role the same DML on tables created by later migrations.
* Independently of roles, BEFORE UPDATE OR DELETE / BEFORE TRUNCATE triggers reject any
  mutation of ``audit_events``, so even the owning role cannot silently rewrite history
  without first dropping the trigger (a DDL change that needs the migrator role).

SQLite (dev/test) has no roles; the migration is a no-op there.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

APPEND_ONLY_TABLES = ("audit_events",)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'staffmissive_app') THEN
            GRANT USAGE ON SCHEMA public TO staffmissive_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO staffmissive_app;
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO staffmissive_app;
            REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM staffmissive_app;
            REVOKE TRUNCATE ON ALL TABLES IN SCHEMA public FROM staffmissive_app;
            REVOKE ALL ON alembic_version FROM staffmissive_app;
            GRANT SELECT ON alembic_version TO staffmissive_app;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public
              GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO staffmissive_app;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public
              GRANT USAGE, SELECT ON SEQUENCES TO staffmissive_app;
          END IF;
        END $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION staffmissive_block_mutation() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION '% on % is not allowed: table is append-only', TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'insufficient_privilege';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION staffmissive_block_mutation();"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION staffmissive_block_mutation();"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
    op.execute("DROP FUNCTION IF EXISTS staffmissive_block_mutation()")
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'staffmissive_app') THEN
            ALTER DEFAULT PRIVILEGES IN SCHEMA public
              REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM staffmissive_app;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public
              REVOKE USAGE, SELECT ON SEQUENCES FROM staffmissive_app;
            REVOKE ALL ON ALL TABLES IN SCHEMA public FROM staffmissive_app;
            REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM staffmissive_app;
          END IF;
        END $$;
        """
    )
