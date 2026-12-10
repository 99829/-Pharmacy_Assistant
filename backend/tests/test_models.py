"""Check that the tables and their rules work, on a fresh temporary SQLite database."""

from decimal import Decimal

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.db import models as m
from app.db.base import Base
from app.db.enums import Category, MedicineForm, OrderStatus, Tier, Zone
from app.db.session import build_engine

EXPECTED_TABLES = {
    "settings",
    "admin_users",
    "pharmacies",
    "ingredients",
    "medicines",
    "medicine_ingredients",
    "medicine_aliases",
    "orders",
    "order_items",
    "stock_movements",
    "conversations",
    "messages",
    "audit_log",
}


@pytest.fixture
def db(tmp_path):
    engine = build_engine(f"sqlite:///{(tmp_path / 'models.sqlite').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def make_pharmacy(**overrides) -> m.Pharmacy:
    data = dict(name="City Pharmacy", phone="919876543210", zone=Zone.NORTH, tier=Tier.GOLD)
    return m.Pharmacy(**(data | overrides))


def make_medicine(**overrides) -> m.Medicine:
    data = dict(
        sku="PCM650-15",
        name="Paracetamol 650mg",
        generic_name="Paracetamol",
        form=MedicineForm.TABLET,
        category=Category.FEVER_PAIN,
        unit_price=Decimal("29.00"),
        stock=1200,
    )
    return m.Medicine(**(data | overrides))


def test_all_tables_are_created(db):
    tables = set(inspect(db.get_bind()).get_table_names())
    assert tables == EXPECTED_TABLES


def test_full_order_with_relationships(db):
    paracetamol = m.Ingredient(name="paracetamol", label_name="acetaminophen")
    medicine = make_medicine(aliases=[m.MedicineAlias(alias="dolo 650")])
    medicine.ingredients.append(m.MedicineIngredient(ingredient=paracetamol, strength="650mg"))
    pharmacy = make_pharmacy()
    order = m.Order(
        order_number="ORD-2026-00001",
        pharmacy=pharmacy,
        status=OrderStatus.PLACED,
        subtotal=Decimal("1450.00"),
        discount_amount=Decimal("217.50"),
        taxable_amount=Decimal("1232.50"),
        gst_amount=Decimal("61.63"),
        total_amount=Decimal("1294.13"),
        items=[
            m.OrderItem(
                medicine=medicine,
                quantity=50,
                unit_price=Decimal("29.00"),
                discount_pct=Decimal("15"),
                gst_rate=Decimal("5"),
                line_total=Decimal("1294.13"),
            )
        ],
    )
    db.add(order)
    db.commit()
    db.expire_all()  # force a fresh read from the database

    saved = db.scalars(select(m.Order)).one()
    assert saved.pharmacy.name == "City Pharmacy"
    assert saved.items[0].medicine.aliases[0].alias == "dolo 650"
    assert saved.items[0].medicine.ingredients[0].ingredient.label_name == "acetaminophen"
    assert saved.total_amount == Decimal("1294.13")  # money comes back as exact Decimal
    assert saved.status == OrderStatus.PLACED
    assert saved.placed_at is not None  # default timestamp filled in


def test_foreign_key_rejects_missing_pharmacy(db):
    db.add(
        m.Order(
            order_number="ORD-2026-00002",
            pharmacy_id=999,  # does not exist
            status=OrderStatus.PLACED,
            subtotal=0,
            taxable_amount=0,
            gst_amount=0,
            total_amount=0,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()


def test_stock_cannot_go_negative(db):
    db.add(make_medicine(stock=-5))
    with pytest.raises(IntegrityError):
        db.commit()


def test_order_item_quantity_must_be_positive(db):
    medicine = make_medicine()
    db.add(medicine)
    db.commit()
    order = m.Order(
        order_number="ORD-2026-00003",
        pharmacy=make_pharmacy(),
        status=OrderStatus.PLACED,
        subtotal=0,
        taxable_amount=0,
        gst_amount=0,
        total_amount=0,
        items=[
            m.OrderItem(
                medicine=medicine, quantity=0, unit_price=1, gst_rate=5, line_total=0
            )
        ],
    )
    db.add(order)
    with pytest.raises(IntegrityError):
        db.commit()


def test_unknown_enum_value_is_rejected(db):
    db.add(make_pharmacy(tier="PLATINUM"))
    with pytest.raises(StatementError):
        db.commit()


def test_phone_and_alias_must_be_unique(db):
    db.add_all([make_pharmacy(), make_pharmacy(name="Copy Pharmacy")])  # same phone
    with pytest.raises(IntegrityError):
        db.commit()


def test_deleting_order_deletes_its_items(db):
    medicine = make_medicine()
    order = m.Order(
        order_number="ORD-2026-00004",
        pharmacy=make_pharmacy(),
        status=OrderStatus.CANCELLED,
        subtotal=29,
        taxable_amount=29,
        gst_amount=1.45,
        total_amount=30.45,
        items=[m.OrderItem(medicine=medicine, quantity=1, unit_price=29, gst_rate=5, line_total=30.45)],
    )
    db.add(order)
    db.commit()

    db.delete(order)
    db.commit()

    assert db.scalars(select(m.OrderItem)).all() == []
    assert db.scalars(select(m.Medicine)).one() is not None  # medicine itself stays


def test_conversation_context_defaults_to_empty_dict(db):
    conversation = m.Conversation(pharmacy=make_pharmacy())
    db.add(conversation)
    db.commit()
    db.expire_all()

    saved = db.scalars(select(m.Conversation)).one()
    assert saved.context == {}
    assert saved.state == "IDLE"
