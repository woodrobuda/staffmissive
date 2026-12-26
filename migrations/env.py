from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from staffmissive import models  # noqa: F401  (register tables)
from staffmissive.db import Base

config = context.config
url = os.environ.get("STAFFMISSIVE_DATABASE_URL", "sqlite:///./staffmissive.db")
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
target_metadata = Base.metadata


def run_offline() -> None:
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    engine = engine_from_config(
        config.get_section(config.config_ini_section) or {}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
