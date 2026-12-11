from sqlalchemy import text

from app.db.session import build_engine


def test_session_can_run_select_1(db):
    assert db.execute(text("SELECT 1")).scalar_one() == 1


def test_sqlite_foreign_keys_and_wal_are_on(tmp_path):
    engine = build_engine(f"sqlite:///{(tmp_path / 'test.sqlite').as_posix()}")

    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert conn.execute(text("PRAGMA journal_mode")).scalar_one() == "wal"

    engine.dispose()


def test_host_postgres_urls_get_psycopg_driver():
    from app.config import Settings

    for url in ("postgres://u:p@h/db?sslmode=require", "postgresql://u:p@h/db?sslmode=require"):
        assert Settings(database_url=url).database_url == "postgresql+psycopg://u:p@h/db?sslmode=require"
