"""The demo catalogue files must stay valid and useful for the demo."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.catalogue_data import CatalogueMedicine, load_catalogue
from app.db.enums import Category


@pytest.fixture(scope="module")
def catalogue():
    return load_catalogue()


def test_catalogue_loads_and_has_enough_products(catalogue):
    assert len(catalogue.medicines) >= 60


def test_every_category_is_represented(catalogue):
    counts = {category: len(items) for category, items in catalogue.by_category().items()}
    assert set(counts) == set(Category)
    assert min(counts.values()) >= 5


def test_every_medicine_has_aliases_and_ingredients(catalogue):
    for medicine in catalogue.medicines:
        assert len(medicine.aliases) >= 2, medicine.sku
        assert len(medicine.ingredients) >= 1, medicine.sku


def test_some_ingredients_have_no_us_label(catalogue):
    """Needed for the RAG 'information not available' demo case."""
    without_label = [i.name for i in catalogue.ingredients.values() if i.label_name is None]
    assert "nimesulide" in without_label


def test_bare_generic_names_are_not_aliases(catalogue):
    """'paracetamol' must stay ambiguous (500mg vs 650mg) so the bot asks which one."""
    all_aliases = {a for m in catalogue.medicines for a in m.aliases}
    assert "paracetamol" not in all_aliases
    assert "azithromycin" not in all_aliases


def test_docs_example_prices_match(catalogue):
    """PHARMA_PROJECT_V2.md §6.3 worked example uses these prices."""
    by_sku = {m.sku: m for m in catalogue.medicines}
    assert by_sku["PCM650-15"].unit_price == Decimal("29.00")
    assert by_sku["AZI500-3"].unit_price == Decimal("65.00")


# --- The validator catches bad data -----------------------------------------

GOOD = dict(
    sku="X-1",
    name="Test 10mg",
    generic_name="Test",
    strength="10mg",
    form="TABLET",
    pack_size="10 tablets/strip",
    composition="Test 10mg",
    category="ALLERGY",
    unit_price="10.00",
    mrp="12.00",
    ingredients=[{"name": "cetirizine", "strength": "10mg"}],
    aliases=["test 10", "tst 10"],
)


@pytest.mark.parametrize(
    "change",
    [
        {"category": "SKIN"},  # unknown category
        {"unit_price": "15.00"},  # above MRP
        {"unit_price": "10.005"},  # more than 2 decimals
        {"aliases": ["Test 10", "tst 10"]},  # not lowercase
        {"aliases": ["test 10"]},  # fewer than 2 aliases
        {"catgory": "ALLERGY"},  # misspelled field name
    ],
)
def test_validator_rejects_bad_rows(change):
    with pytest.raises(ValidationError):
        CatalogueMedicine(**(GOOD | change))


def test_good_row_passes():
    assert CatalogueMedicine(**GOOD).gst_rate == Decimal("5")
