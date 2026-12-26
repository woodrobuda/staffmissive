"""FIND-20261101-001: the runtime DB role must not be able to tamper with the audit chain.

Runs only against a real PostgreSQL (SQLite has no roles/triggers). Set
``STAFFMISSIVE_TEST_POSTGRES_URL`` to a superuser/owner URL on a scratch database; the
``postgres-migrations`` CI job does this. The test creates ``staffmissive_app`` if needed.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from staffmissive import audit

PG_URL = os.environ.get("STAFFMISSIVE_TEST_POSTGRES_URL", "")
APP_PW = "ci-app-not-a-secret"

pytestmark = pytest.mark.skipif(not PG_URL, reason="STAFFMISSIVE_TEST_POSTGRES_URL not set")


@pytest.fixture()
def migrated(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Engine, Engine]]:
    owner = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    with owner.connect() as c:
        if not c.execute(text("SELECT 1 FROM pg_roles WHERE rolname='staffmissive_app'")).first():
            c.execute(text(f"CREATE ROLE staffmissive_app LOGIN PASSWORD '{APP_PW}'"))
    monkeypatch.setenv("STAFFMISSIVE_DATABASE_URL", PG_URL)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    app_url = make_url(PG_URL).set(username="staffmissive_app", password=APP_PW)
    app = create_engine(app_url)
    try:
        yield owner, app
    finally:
        app.dispose()
        command.downgrade(cfg, "base")
        owner.dispose()


def _seed(app: Engine) -> None:
    with Session(app) as s:
        audit.record(s, org="org-ci", actor="ci", action="ci.test", rtype="ci", rid=1)
        audit.record(s, org="org-ci", actor="ci", action="ci.test", rtype="ci", rid=2)
        s.commit()


@pytest.mark.parametrize(
    "sql",
    ["UPDATE audit_events SET action='tampered'", "DELETE FROM audit_events", "TRUNCATE audit_events"],
)
def test_runtime_role_cannot_mutate_audit_events(migrated: tuple[Engine, Engine], sql: str) -> None:
    _owner, app = migrated
    _seed(app)  # runtime role can append
    with app.connect() as c, pytest.raises(DBAPIError, match="permission denied"):
        c.execute(text(sql))
    with app.connect() as c:
        assert c.execute(text("SELECT count(*) FROM audit_events")).scalar_one() == 2


@pytest.mark.parametrize(
    "sql",
    ["UPDATE audit_events SET action='tampered'", "DELETE FROM audit_events", "TRUNCATE audit_events"],
)
def test_trigger_blocks_even_the_owner(migrated: tuple[Engine, Engine], sql: str) -> None:
    owner, app = migrated
    _seed(app)
    with owner.connect() as c, pytest.raises(DBAPIError, match="append-only"):
        c.execute(text(sql))
    with Session(app) as s:
        assert audit.verify_chain(s).valid


def test_runtime_role_keeps_normal_dml_and_no_ddl(migrated: tuple[Engine, Engine]) -> None:
    _owner, app = migrated
    with app.begin() as c:
        c.execute(text("SELECT count(*) FROM messages"))
        c.execute(text("DELETE FROM messages WHERE id = -1"))
    with app.connect() as c, pytest.raises(DBAPIError, match="must be owner"):
        c.execute(text("DROP TRIGGER audit_events_append_only ON audit_events"))
