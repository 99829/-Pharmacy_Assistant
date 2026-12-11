"""Fill the database with demo master data (Step 0.10).

Creates: business settings, 2 dashboard logins, ~40 pharmacies, the medicine
catalogue (ingredients, aliases, stock, expiry) and an opening-stock ledger entry
per medicine. Order history is added later (Step 1.10), using the real services.

Run from backend/ (after `alembic upgrade head`):
    python -m scripts.seed            # only works on an empty database
    python -m scripts.seed --reset    # wipe ALL data first, then seed
    python -m scripts.seed --reset --seed 7 --pharmacies 60

Same --seed value => same data every time (reproducible demos and tests).
"""

import argparse
import random
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from faker import Faker
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.catalogue_data import Catalogue, CatalogueMedicine, load_catalogue
from app.db import models as m
from app.db.base import Base
from app.db.enums import ActorType, AdminRole, StockMovementReason, Tier, Zone
from app.default_settings import DEFAULT_SETTINGS
from app.security import hash_password
from scripts.seed_orders import seed_order_history

# ---------------------------------------------------------------------------
# Fixed demo data (used in the docs, demo script and tests)
# ---------------------------------------------------------------------------

DEMO_PHARMACIES = [
    dict(name="City Pharmacy", owner_name="Rajesh Patel", phone="919876543210",
         zone=Zone.NORTH, tier=Tier.GOLD, credit_limit=Decimal("150000")),
    dict(name="Main Pharmacy", owner_name="Priya Sharma", phone="918765432109",
         zone=Zone.SOUTH, tier=Tier.SILVER, credit_limit=Decimal("100000")),
    dict(name="Star Pharmacy", owner_name="Ahmad Khan", phone="919999999999",
         zone=Zone.EAST, tier=Tier.STANDARD, credit_limit=Decimal("50000")),
]

# Demo logins. Shown on the login page in the demo; change before any real use.
DEMO_ADMINS = [
    ("admin@demo.com", "Demo Admin", AdminRole.ADMIN, "Admin@12345"),
    ("staff@demo.com", "Demo Staff", AdminRole.STAFF, "Staff@12345"),
]

# Medicines used in the docs' worked examples: always kept healthy (in stock, not expiring).
PROTECTED_SKUS = {"PCM500-15", "PCM650-15", "AZI500-3"}

TIER_WEIGHTS = {Tier.GOLD: 20, Tier.SILVER: 30, Tier.STANDARD: 50}
CREDIT_LIMIT_RANGE = {  # (min, max) in ₹, rounded to 5,000
    Tier.GOLD: (150_000, 300_000),
    Tier.SILVER: (75_000, 150_000),
    Tier.STANDARD: (25_000, 75_000),
}
PHARMACY_NAME_PATTERNS = [
    "{last} Medical Store",
    "{last} Pharmacy",
    "Shree {first} Medicals",
    "{last} Chemists",
    "{first} Medicos",
    "New {last} Medical Hall",
]

LOW_STOCK_COUNT = 5
OUT_OF_STOCK_COUNT = 1
EXPIRING_COUNT = 3


@dataclass
class SeedReport:
    counts: dict[str, int] = field(default_factory=dict)
    tier_mix: dict[str, int] = field(default_factory=dict)
    low_stock: list[str] = field(default_factory=list)
    out_of_stock: list[str] = field(default_factory=list)
    expiring: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------


def ensure_migrated(db: Session) -> None:
    if not inspect(db.get_bind()).has_table("medicines"):
        raise SystemExit("Tables not found. Run `alembic upgrade head` first.")


def has_data(db: Session) -> bool:
    return (db.scalar(select(func.count()).select_from(m.Medicine)) or 0) > 0


# The knowledge base takes ~15 min to rebuild and isn't demo data: resets keep it.
KB_TABLES = frozenset({"kb_documents", "kb_chunks"})


def reset_database(db: Session, keep: frozenset[str] = KB_TABLES) -> None:
    """Delete every row from every table except `keep` (children before parents). Keeps the schema."""
    for table in reversed(Base.metadata.sorted_tables):
        if table.name not in keep:
            db.execute(table.delete())
    db.commit()
    # The rows are gone from the database, but the session may still remember the old
    # Python objects. Forget them, or re-seeding reuses their ids and SQLAlchemy warns.
    db.expunge_all()


# ---------------------------------------------------------------------------
# Seeding steps
# ---------------------------------------------------------------------------


def seed_settings(db: Session) -> None:
    db.add_all(m.Setting(key=key, value=value) for key, value in DEFAULT_SETTINGS.items())


def seed_admins(db: Session) -> None:
    existing = set(db.scalars(select(m.AdminUser.email)))  # a demo reset keeps logins
    db.add_all(
        m.AdminUser(email=email, name=name, role=role, password_hash=hash_password(password))
        for email, name, role, password in DEMO_ADMINS
        if email not in existing
    )


def _random_phone(rng: random.Random, taken: set[str]) -> str:
    while True:
        phone = f"91{rng.choice('6789')}{rng.randrange(10**8, 10**9)}"  # 91 + 10 digits
        if phone not in taken:
            taken.add(phone)
            return phone


def _random_pharmacy_name(rng: random.Random, fake: Faker, taken: set[str]) -> str:
    while True:
        pattern = rng.choice(PHARMACY_NAME_PATTERNS)
        name = pattern.format(first=fake.first_name(), last=fake.last_name())
        if name not in taken:
            taken.add(name)
            return name


def _tier_plan(rng: random.Random, total: int) -> list[Tier]:
    """Exact tier mix (20/30/50%) for the generated pharmacies, in random order.
    Pure random draws can drift a lot on small numbers (e.g. 12 GOLD out of 40)."""
    weight_sum = sum(TIER_WEIGHTS.values())
    target = {tier: round(total * w / weight_sum) for tier, w in TIER_WEIGHTS.items()}
    target[Tier.STANDARD] = total - target[Tier.GOLD] - target[Tier.SILVER]  # absorb rounding
    for demo in DEMO_PHARMACIES:  # the fixed demo pharmacies already use one slot each
        target[demo["tier"]] -= 1

    plan = [tier for tier, n in target.items() for _ in range(max(0, n))]
    rng.shuffle(plan)
    return plan


def seed_pharmacies(db: Session, rng: random.Random, fake: Faker, total: int) -> None:
    phones = {p["phone"] for p in DEMO_PHARMACIES}
    names = {p["name"] for p in DEMO_PHARMACIES}
    zones = list(Zone)

    for demo in DEMO_PHARMACIES:
        db.add(m.Pharmacy(**demo, address=f"Demo Road, {demo['zone'].title()} Zone"))

    for tier in _tier_plan(rng, total):
        low, high = CREDIT_LIMIT_RANGE[tier]
        zone = rng.choice(zones)
        db.add(
            m.Pharmacy(
                name=_random_pharmacy_name(rng, fake, names),
                owner_name=fake.name(),
                phone=_random_phone(rng, phones),
                zone=zone,
                address=f"{fake.building_number()}, {fake.street_name()}, {zone.title()} Zone",
                tier=tier,
                credit_limit=Decimal(rng.randrange(low, high + 1, 5_000)),
            )
        )


def _stock_profile(medicine: CatalogueMedicine) -> tuple[range, int]:
    """Cheap, fast-moving items are stocked deeper than expensive ones.
    Returns (normal stock range in packs, reorder level)."""
    if medicine.unit_price < 50:
        return range(800, 2001, 10), 300
    if medicine.unit_price < 150:
        return range(300, 901, 10), 120
    return range(100, 401, 5), 50


def seed_catalogue(
    db: Session, catalogue: Catalogue, rng: random.Random, today: date, report: SeedReport
) -> None:
    ingredients = {
        info.name: m.Ingredient(name=info.name, label_name=info.label_name, synonyms=info.synonyms)
        for info in catalogue.ingredients.values()
    }
    db.add_all(ingredients.values())

    # Pick which products start in a "problem" state, so the dashboard has alerts to show.
    candidates = sorted(med.sku for med in catalogue.medicines if med.sku not in PROTECTED_SKUS)
    special = rng.sample(candidates, LOW_STOCK_COUNT + OUT_OF_STOCK_COUNT + EXPIRING_COUNT)
    low_skus = set(special[:LOW_STOCK_COUNT])
    out_skus = set(special[LOW_STOCK_COUNT : LOW_STOCK_COUNT + OUT_OF_STOCK_COUNT])
    expiring_skus = set(special[LOW_STOCK_COUNT + OUT_OF_STOCK_COUNT :])

    for item in catalogue.medicines:
        stock_range, reorder_level = _stock_profile(item)
        stock = rng.choice(stock_range)
        expiry = today + timedelta(days=rng.randint(180, 900))

        if item.sku in low_skus:
            stock = rng.randint(reorder_level // 5, reorder_level - 1)
            report.low_stock.append(f"{item.name} ({stock} left, reorder at {reorder_level})")
        elif item.sku in out_skus:
            stock = 0
            report.out_of_stock.append(item.name)
        if item.sku in expiring_skus:
            expiry = today + timedelta(days=rng.randint(5, 25))
            report.expiring.append(f"{item.name} (expires {expiry.isoformat()})")

        medicine = m.Medicine(
            **item.model_dump(exclude={"ingredients", "aliases"}),
            stock=stock,
            reorder_level=reorder_level,
            expiry_date=expiry,
            aliases=[m.MedicineAlias(alias=alias) for alias in item.aliases],
            ingredients=[
                m.MedicineIngredient(ingredient=ingredients[ref.name], strength=ref.strength)
                for ref in item.ingredients
            ],
        )
        db.add(medicine)

        # Ledger rule: every unit of stock has a recorded reason, starting with day one.
        if stock:
            db.add(
                m.StockMovement(
                    medicine=medicine,
                    change=stock,
                    reason=StockMovementReason.ADJUSTMENT,
                    note="Opening stock",
                )
            )


def seed_master_data(
    db: Session,
    *,
    seed: int = 42,
    pharmacy_count: int = 40,
    today: date | None = None,
    catalogue: Catalogue | None = None,
) -> SeedReport:
    """Seed everything except order history. Commits once at the end."""
    rng = random.Random(seed)
    fake = Faker("en_IN")
    fake.seed_instance(seed)
    today = today or date.today()
    report = SeedReport()

    seed_settings(db)
    seed_admins(db)
    seed_pharmacies(db, rng, fake, pharmacy_count)
    seed_catalogue(db, catalogue or load_catalogue(), rng, today, report)
    db.add(
        m.AuditLog(
            actor_type=ActorType.SYSTEM,
            action="DATA_SEEDED",
            entity_type="SYSTEM",
            details={"seed": seed, "pharmacies": pharmacy_count, "today": today.isoformat()},
        )
    )
    db.commit()

    for name, model in [
        ("settings", m.Setting),
        ("admin users", m.AdminUser),
        ("pharmacies", m.Pharmacy),
        ("ingredients", m.Ingredient),
        ("medicines", m.Medicine),
        ("aliases", m.MedicineAlias),
        ("stock movements", m.StockMovement),
    ]:
        report.counts[name] = db.scalar(select(func.count()).select_from(model)) or 0
    report.tier_mix = dict(
        db.execute(select(m.Pharmacy.tier, func.count()).group_by(m.Pharmacy.tier)).all()
    )
    return report


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def print_report(report: SeedReport) -> None:
    print("\n✅ Seed complete\n")
    for name, count in report.counts.items():
        print(f"  {name:<16} {count:>4}")
    print("\n  Pharmacy tiers: " + ", ".join(f"{t} {n}" for t, n in sorted(report.tier_mix.items())))
    print("\n  ⚠️  Low stock:     " + "; ".join(report.low_stock))
    print("  ⛔ Out of stock:  " + "; ".join(report.out_of_stock))
    print("  ⏳ Expiring soon: " + "; ".join(report.expiring))
    print("\n  Demo logins:")
    for email, _, role, password in DEMO_ADMINS:
        print(f"    {role:<5}  {email:<16} / {password}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # emojis/₹ on Windows terminals

    parser = argparse.ArgumentParser(description="Seed demo master data.")
    parser.add_argument("--reset", action="store_true", help="delete ALL existing data first")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default 42)")
    parser.add_argument("--pharmacies", type=int, default=40, help="number of pharmacies")
    parser.add_argument("--months", type=int, default=12, help="months of order history (0 = none)")
    args = parser.parse_args(argv)

    from app.db.session import SessionLocal  # imported here so tests can use their own DB

    with SessionLocal() as db:
        ensure_migrated(db)
        if has_data(db):
            if not args.reset:
                print("Database already has data. Run with --reset to wipe and re-seed.")
                return 1
            reset_database(db)
            print("🗑️  Existing data deleted.")
        report = seed_master_data(db, seed=args.seed, pharmacy_count=args.pharmacies)
        history = None
        if args.months > 0:
            print(f"⏳ Generating {args.months} months of orders (about a minute)...")
            history = seed_order_history(db, seed=args.seed, months=args.months)

    print_report(report)
    if history:
        print(f"  Orders: {history.orders} since {history.first_day} "
              f"({', '.join(f'{s} {n}' for s, n in history.statuses.most_common())})")
        print(f"  Restocks: {history.restocks}, payments: {history.payments}, "
              f"churned: {', '.join(history.churned)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
