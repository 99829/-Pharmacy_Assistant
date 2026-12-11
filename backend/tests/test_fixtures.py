"""The shared fixtures in conftest.py must keep tests isolated and away from real data."""

import pytest
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.db import models as m
from app.db.session import engine as app_engine


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def test_app_never_points_at_the_real_database():
    real_db = "backend/pharma.sqlite"
    assert real_db not in get_settings().database_url
    assert real_db not in str(app_engine.url)
    assert get_settings().app_env == "test"


def test_empty_db_has_tables_but_no_rows(db):
    assert count(db, m.Medicine) == 0
    assert count(db, m.Pharmacy) == 0


def test_seeded_db_has_demo_data(seeded_db):
    assert count(seeded_db, m.Medicine) == 62
    assert count(seeded_db, m.Pharmacy) == 40


@pytest.mark.parametrize("run", [1, 2])
def test_each_test_gets_a_fresh_copy(seeded_db, run):
    """Both runs start with 40 pharmacies, even though each run deletes them all."""
    assert count(seeded_db, m.Pharmacy) == 40
    seeded_db.execute(delete(m.Conversation))
    seeded_db.execute(delete(m.Pharmacy))
    seeded_db.commit()
    assert count(seeded_db, m.Pharmacy) == 0


def test_client_uses_the_test_database(client, seeded_db):
    assert client.get("/health").json()["database"] == "ok"
