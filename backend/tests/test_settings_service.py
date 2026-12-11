from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.db.enums import ActorType, Tier
from app.db.models import AuditLog, Setting
from app.default_settings import DEFAULT_SETTINGS
from app.errors import NotFoundError, ValidationFailedError
from app.services import settings_service as settings


# --- reading -------------------------------------------------------------------


def test_get_returns_stored_value(seeded_db):
    assert settings.get_setting(seeded_db, "max_line_qty") == 10000


def test_get_falls_back_to_default_when_not_stored(db):
    assert db.scalar(select(func.count()).select_from(Setting)) == 0  # empty database
    assert settings.get_setting(db, "draft_ttl_minutes") == 30


def test_unknown_key_raises(db):
    with pytest.raises(NotFoundError):
        settings.get_setting(db, "free_money")


def test_returned_values_are_copies(db):
    value = settings.get_setting(db, "tier_discounts")
    value["GOLD"] = 99
    assert settings.get_setting(db, "tier_discounts")["GOLD"] == 15
    assert DEFAULT_SETTINGS["tier_discounts"]["GOLD"] == 15


def test_get_typed_returns_decimals_and_enums(seeded_db):
    tiers = settings.get_typed(seeded_db, "tier_discounts")
    assert tiers == {Tier.GOLD: Decimal("15"), Tier.SILVER: Decimal("10"), Tier.STANDARD: Decimal("0")}

    bulk = settings.get_typed(seeded_db, "bulk_discount")
    assert bulk.threshold == Decimal("25000") and bulk.extra_pct == Decimal("2")


def test_get_all_settings_includes_every_key(db):
    assert set(settings.get_all_settings(db)) == set(DEFAULT_SETTINGS)


# --- writing -------------------------------------------------------------------


def test_set_saves_value_and_writes_audit_entry(seeded_db):
    settings.set_setting(
        seeded_db,
        "tier_discounts",
        {"GOLD": 18, "SILVER": 10, "STANDARD": 0},
        actor_type=ActorType.ADMIN,
        actor_id=1,
    )
    seeded_db.commit()

    assert settings.get_typed(seeded_db, "tier_discounts")[Tier.GOLD] == Decimal("18")
    entry = seeded_db.scalars(
        select(AuditLog).where(AuditLog.action == "SETTINGS_UPDATED")
    ).one()
    assert entry.actor_id == 1
    assert entry.details["key"] == "tier_discounts"
    assert entry.details["old"]["GOLD"] == 15
    assert entry.details["new"]["GOLD"] == "18"  # Decimals are stored as exact strings


def test_set_creates_row_when_missing(db):
    settings.set_setting(db, "max_line_qty", 500)
    db.commit()
    assert db.get(Setting, "max_line_qty").value == 500


def test_service_does_not_commit(seeded_db):
    """Services leave the commit to the caller: a rollback undoes the change."""
    settings.set_setting(seeded_db, "max_line_qty", 1)
    seeded_db.rollback()
    assert settings.get_setting(seeded_db, "max_line_qty") == 10000


@pytest.mark.parametrize(
    ("key", "bad_value"),
    [
        ("tier_discounts", {"GOLD": 150, "SILVER": 10, "STANDARD": 0}),  # over 100%
        ("tier_discounts", {"GOLD": 15, "SILVER": 10}),  # tier missing
        ("tier_discounts", {"GOLD": 15, "SILVER": 10, "STANDARD": 0, "PLATINUM": 5}),
        ("bulk_discount", {"threshold": -1, "extra_pct": 2}),
        ("bulk_discount", {"threshold": 25000}),  # field missing
        ("max_line_qty", 0),
        ("draft_ttl_minutes", 5000),
        ("store_info", {"name": ""}),
    ],
)
def test_invalid_values_are_rejected_and_nothing_is_written(seeded_db, key, bad_value):
    before = settings.get_setting(seeded_db, key)

    with pytest.raises(ValidationFailedError):
        settings.set_setting(seeded_db, key, bad_value)

    assert settings.get_setting(seeded_db, key) == before
    assert seeded_db.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "SETTINGS_UPDATED")
    ) == 0


def test_setting_unknown_key_is_rejected(db):
    with pytest.raises(NotFoundError):
        settings.set_setting(db, "free_money", True)
