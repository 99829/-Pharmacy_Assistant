"""The seed script must produce correct, consistent, reproducible demo data."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import models as m
from app.db.base import Base
from app.db.enums import Tier
from app.db.session import build_engine
from app.default_settings import DEFAULT_SETTINGS
from app.security import verify_password
from scripts.seed import DEMO_ADMINS, PROTECTED_SKUS, reset_database, seed_master_data

TODAY = date(2026, 12, 10)


def new_db(tmp_path, name: str) -> Session:
    engine = build_engine(f"sqlite:///{(tmp_path / name).as_posix()}")
    Base.metadata.create_all(engine)
    return Session(engine)


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """Seeded ONCE for this file and shared by the read-only tests below (seeding is
    slow-ish because of password hashing). Tests that modify data use their own `db`."""
    db = new_db(tmp_path_factory.mktemp("seed"), "seed.sqlite")
    report = seed_master_data(db, seed=42, pharmacy_count=40, today=TODAY)
    yield db, report
    db.close()


def count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def test_counts(seeded):
    db, report = seeded
    assert count(db, m.Pharmacy) == 40
    assert count(db, m.Medicine) == 62
    assert count(db, m.AdminUser) == 2
    assert {s.key for s in db.scalars(select(m.Setting))} == set(DEFAULT_SETTINGS)
    assert report.counts["medicines"] == 62


def test_demo_pharmacies_exist(seeded):
    db, _ = seeded
    city = db.scalars(select(m.Pharmacy).where(m.Pharmacy.phone == "919876543210")).one()
    assert (city.name, city.tier) == ("City Pharmacy", Tier.GOLD)


def test_tier_mix_is_20_30_50_percent(seeded):
    _, report = seeded
    assert report.tier_mix == {Tier.GOLD: 8, Tier.SILVER: 12, Tier.STANDARD: 20}


def test_phones_are_valid_indian_numbers(seeded):
    db, _ = seeded
    for phone in db.scalars(select(m.Pharmacy.phone)):
        assert len(phone) == 12 and phone.startswith("91") and phone[2] in "6789", phone


def test_stock_ledger_matches_stock(seeded):
    """Every unit of stock must be explained by stock_movements."""
    db, _ = seeded
    ledger = dict(
        db.execute(
            select(m.StockMovement.medicine_id, func.sum(m.StockMovement.change)).group_by(
                m.StockMovement.medicine_id
            )
        ).all()
    )
    for medicine in db.scalars(select(m.Medicine)):
        assert ledger.get(medicine.id, 0) == medicine.stock, medicine.name


def test_dashboard_alert_cases_exist(seeded):
    db, report = seeded
    medicines = db.scalars(select(m.Medicine)).all()
    low = [x for x in medicines if 0 < x.stock < x.reorder_level]
    out = [x for x in medicines if x.stock == 0]
    expiring = [x for x in medicines if x.expiry_date <= TODAY + timedelta(days=30)]
    assert (len(low), len(out), len(expiring)) == (5, 1, 3)
    assert len(report.low_stock) == 5


def test_docs_example_medicines_stay_healthy(seeded):
    db, _ = seeded
    for medicine in db.scalars(select(m.Medicine).where(m.Medicine.sku.in_(PROTECTED_SKUS))):
        assert medicine.stock >= medicine.reorder_level
        assert medicine.expiry_date > TODAY + timedelta(days=30)


def test_medicine_has_aliases_and_ingredients(seeded):
    db, _ = seeded
    dolo = db.scalars(
        select(m.Medicine).join(m.MedicineAlias).where(m.MedicineAlias.alias == "dolo 650")
    ).one()
    assert dolo.sku == "PCM650-15"
    assert dolo.ingredients[0].ingredient.label_name == "acetaminophen"


def test_admin_passwords_are_hashed_and_verify(seeded):
    db, _ = seeded
    for email, _, _, password in DEMO_ADMINS:
        user = db.scalars(select(m.AdminUser).where(m.AdminUser.email == email)).one()
        assert user.password_hash != password
        assert verify_password(password, user.password_hash)


def test_same_seed_gives_same_data(tmp_path):
    names = []
    for i in range(2):
        db = new_db(tmp_path, f"repeat{i}.sqlite")
        seed_master_data(db, seed=42, pharmacy_count=40, today=TODAY)
        names.append(db.scalars(select(m.Pharmacy.name).order_by(m.Pharmacy.id)).all())
        db.close()
    assert names[0] == names[1]


def test_reset_then_reseed_does_not_duplicate(db):
    seed_master_data(db, seed=42, pharmacy_count=40, today=TODAY)
    reset_database(db)
    assert count(db, m.Medicine) == 0
    seed_master_data(db, seed=42, pharmacy_count=40, today=TODAY)
    assert count(db, m.Medicine) == 62
    assert count(db, m.Pharmacy) == 40
