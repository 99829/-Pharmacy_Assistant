"""Migrations must build exactly the schema described by the models.

If you change a model but forget `alembic revision --autogenerate`, this fails.
"""

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from app.db.base import Base

BACKEND_DIR = Path(__file__).resolve().parent.parent


def alembic_config(db_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", db_url)
    return config


def test_migrations_match_models(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'migrations.sqlite').as_posix()}"
    command.upgrade(alembic_config(db_url), "head")

    engine = create_engine(db_url)
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={"compare_type": True})
        differences = compare_metadata(context, Base.metadata)
    engine.dispose()

    assert differences == [], f"Models and migrations differ, write a migration: {differences}"


def test_downgrade_removes_everything(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'roundtrip.sqlite').as_posix()}"
    config = alembic_config(db_url)

    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = create_engine(db_url)
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()
