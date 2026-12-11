"""Business settings (tier discounts, bulk rule, limits, store info).

Stored in the `settings` table as key -> JSON. Every key has a schema below, so
a bad value (e.g. GOLD discount 150%) is rejected before it is saved.
If a key is missing from the database, its default from app/default_settings.py is used.

    get_setting(db, "max_line_qty")            -> 10000           (raw JSON value)
    get_typed(db, "tier_discounts")            -> {Tier.GOLD: Decimal("15"), ...}
    set_setting(db, "max_line_qty", 5000, actor_type=ActorType.ADMIN, actor_id=1)
"""

from copy import deepcopy
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ActorType, Tier
from app.db.models import Setting
from app.default_settings import DEFAULT_SETTINGS
from app.errors import NotFoundError, ValidationFailedError
from app.services.audit import log_event

# ---------------------------------------------------------------------------
# Schemas: what a valid value looks like for each key
# ---------------------------------------------------------------------------

Percent = Annotated[Decimal, Field(ge=0, le=100)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BulkDiscount(_Strict):
    threshold: Annotated[Decimal, Field(ge=0)]  # ₹ subtotal from which the bonus applies
    extra_pct: Percent


class StoreInfo(_Strict):
    name: Annotated[str, Field(min_length=1, max_length=255)]
    phone: str
    email: str
    gstin: str
    address: str


class _TierDiscounts(_Strict):
    """Wrapper so a plain dict can have a 'every tier must be present' rule."""

    value: dict[Tier, Percent]

    @field_validator("value")
    @classmethod
    def all_tiers_present(cls, value: dict[Tier, Decimal]) -> dict[Tier, Decimal]:
        missing = set(Tier) - set(value)
        if missing:
            raise ValueError(f"missing tiers: {', '.join(sorted(t.value for t in missing))}")
        return value


SCHEMAS: dict[str, TypeAdapter] = {
    "tier_discounts": TypeAdapter(_TierDiscounts),
    "bulk_discount": TypeAdapter(BulkDiscount),
    "max_line_qty": TypeAdapter(Annotated[int, Field(gt=0, le=1_000_000)]),
    "draft_ttl_minutes": TypeAdapter(Annotated[int, Field(ge=1, le=1440)]),
    "expiry_alert_days": TypeAdapter(Annotated[int, Field(ge=1, le=365)]),
    "store_info": TypeAdapter(StoreInfo),
}

# Every default must have a schema, and every schema a default.
assert set(SCHEMAS) == set(DEFAULT_SETTINGS), "settings schemas and defaults are out of sync"


def _validate(key: str, value: Any) -> Any:
    """Validate a value against its key's schema and return the typed result."""
    if key not in SCHEMAS:
        raise NotFoundError(f"Unknown setting '{key}'", key=key)
    payload = {"value": value} if key == "tier_discounts" else value
    try:
        typed = SCHEMAS[key].validate_python(payload)
    except ValidationError as exc:
        def where(loc: tuple) -> str:
            parts = loc[1:] if key == "tier_discounts" else loc  # hide the internal wrapper field
            return ".".join(map(str, parts)) or key

        problems = "; ".join(f"{where(e['loc'])}: {e['msg']}" for e in exc.errors())
        raise ValidationFailedError(f"Invalid value for '{key}': {problems}", key=key) from exc
    return typed.value if key == "tier_discounts" else typed


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


def get_setting(db: Session, key: str) -> Any:
    """Raw JSON value for a key, falling back to the default. Returns a copy."""
    if key not in SCHEMAS:
        raise NotFoundError(f"Unknown setting '{key}'", key=key)
    row = db.get(Setting, key)
    return deepcopy(row.value if row is not None else DEFAULT_SETTINGS[key])


def get_typed(db: Session, key: str) -> Any:
    """Validated, typed value (Decimals, enums, models). Use this in business logic."""
    return _validate(key, get_setting(db, key))


def get_all_settings(db: Session) -> dict[str, Any]:
    """Every setting (stored value, or default if not stored). For the Settings page."""
    stored = {row.key: row.value for row in db.scalars(select(Setting))}
    return {key: deepcopy(stored.get(key, default)) for key, default in DEFAULT_SETTINGS.items()}


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------


def set_setting(
    db: Session,
    key: str,
    value: Any,
    *,
    actor_type: ActorType = ActorType.ADMIN,
    actor_id: int | None = None,
) -> Any:
    """Validate and save a setting, and record the change in the audit log.

    Raises NotFoundError (unknown key) or ValidationFailedError (bad value); in
    that case nothing is written. The caller commits.
    """
    typed = _validate(key, value)
    json_value = TypeAdapter(Any).dump_python(typed, mode="json")  # Decimal -> "15", etc.

    old_value = get_setting(db, key)
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=json_value))
    else:
        row.value = json_value

    log_event(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="SETTINGS_UPDATED",
        entity_type="SETTINGS",
        details={"key": key, "old": old_value, "new": json_value},
    )
    db.flush()
    return json_value
