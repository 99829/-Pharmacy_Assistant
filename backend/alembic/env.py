"""Alembic migration environment.

- Database URL: `sqlalchemy.url` from alembic.ini if set (tests use this),
  otherwise DATABASE_URL from backend/.env (via app.config).
- Target metadata: all models in app.db.models, so `--autogenerate` can compare
  the models with the real database and write the migration for us.
"""

from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context
from app.config import get_settings
from app.db import models  # noqa: F401  (import registers every table on Base.metadata)
from app.db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url() -> str:
    return config.get_main_option("sqlalchemy.url") or get_settings().database_url


def configure(**kwargs) -> None:
    url = kwargs.pop("url", None) or get_url()
    context.configure(
        target_metadata=target_metadata,
        # SQLite can't ALTER most things in place; "batch mode" rebuilds the
        # table behind the scenes. Harmless on Postgres.
        render_as_batch=url.startswith("sqlite"),
        compare_type=True,  # notice column type changes too (e.g. String(50) -> String(100))
        **kwargs,
    )


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    configure(url=get_url(), literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect to the database and apply migrations."""
    # A plain engine on purpose: no foreign_keys=ON pragma, because SQLite batch
    # mode copies tables around and would trip over foreign keys mid-migration.
    engine = create_engine(get_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        configure(connection=connection, url=get_url())
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
