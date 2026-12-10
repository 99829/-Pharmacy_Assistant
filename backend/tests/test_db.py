from sqlalchemy import text

from app.db.session import SessionLocal, build_engine


def test_session_can_run_select_1():
    with SessionLocal() as db:
        assert db.execute(text("SELECT 1")).scalar_one() == 1


def test_sqlite_foreign_keys_are_on(tmp_path):
    engine = build_engine(f"sqlite:///{(tmp_path / 'test.sqlite').as_posix()}")

    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert conn.execute(text("PRAGMA journal_mode")).scalar_one() == "wal"

    engine.dispose()


def test_health_reports_database_ok():
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).get("/health")

    assert response.json()["database"] == "ok"
