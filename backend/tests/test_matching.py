"""Medicine matching: what pharmacies type -> the right catalogue medicine.

Golden rule tested throughout: NEVER silently pick a different strength.
When unsure, return AMBIGUOUS (the bot asks) or NOT_FOUND (the bot says so).
"""

import pytest
from sqlalchemy import select

from app.db.models import Medicine
from app.services.matching import MatchStatus, MedicineIndex, match_medicine, normalize


@pytest.fixture
def index(seeded_db):
    return MedicineIndex.from_db(seeded_db)


def sku_of(seeded_db, medicine_id):
    return seeded_db.get(Medicine, medicine_id).sku


def assert_matched(index, db, text, sku, method=None):
    result = index.match(text)
    assert result.status == MatchStatus.MATCHED, f"{text!r}: {result}"
    assert sku_of(db, result.medicine.medicine_id) == sku, f"{text!r} matched the wrong medicine"
    if method:
        assert result.method == method, f"{text!r}: expected {method}, got {result.method}"
    return result


def option_skus(db, result):
    return {sku_of(db, o.medicine_id) for o in result.options}


# --- normalize --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  DOLO   650 ", "dolo 650"),
        ("Dolo 650mg", "dolo 650"),
        ("dolo 650 mg tablets", "dolo 650"),
        ("Taxim-O 200", "taxim o 200"),
        ("Pan 40 strips", "pan 40"),
        ("uprise d3 60k", "uprise d3 60k"),  # not mangled
        ("Paracetamol 250mg/5ml", "paracetamol 250 5"),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


# --- exact: aliases, names, SKUs --------------------------------------------------


@pytest.mark.parametrize(
    ("text", "sku"),
    [
        ("dolo 650", "PCM650-15"),
        ("Dolo 650 mg", "PCM650-15"),
        ("DOLO-650", "PCM650-15"),
        ("dolo 650 tab", "PCM650-15"),
        ("pan 40", "PAN40-15"),
        ("taxim-o 200", "CFX200-10"),
        ("taxim o 200", "CFX200-10"),
        ("augmentin", "AMC625-10"),
        ("Azithromycin 500mg", "AZI500-3"),  # full product name
        ("PCM650-15", "PCM650-15"),  # SKU
    ],
)
def test_exact_matches(index, seeded_db, text, sku):
    assert_matched(index, seeded_db, text, sku, method="exact")


# --- generic names and brand families ------------------------------------------------


def test_unique_generic_name_matches(index, seeded_db):
    assert_matched(index, seeded_db, "cetirizine", "CET10-10", method="family")


def test_generic_with_several_strengths_is_ambiguous(index, seeded_db):
    result = index.match("paracetamol")
    assert result.status == MatchStatus.AMBIGUOUS
    assert option_skus(seeded_db, result) == {"PCM500-15", "PCM650-15", "PCM250S-60"}
    # combination products are NOT offered for a plain generic name
    assert "IBUPCM-20" not in option_skus(seeded_db, result)


def test_brand_without_strength_is_ambiguous(index, seeded_db):
    result = index.match("azee")
    assert result.status == MatchStatus.AMBIGUOUS
    assert option_skus(seeded_db, result) == {"AZI500-3", "AZI250-6"}


def test_ingredient_synonym_works(index, seeded_db):
    result = index.match("pcm")
    assert result.status == MatchStatus.AMBIGUOUS
    assert "PCM650-15" in option_skus(seeded_db, result)


# --- brand + a strength we stock under another brand ----------------------------------


def test_brand_with_other_strength_finds_same_ingredient(index, seeded_db):
    """Dolo is a paracetamol brand. 'dolo 500' = Paracetamol 500mg, NOT Dolo 650."""
    assert_matched(index, seeded_db, "dolo 500", "PCM500-15", method="strength")


def test_brand_strength_finds_syrup(index, seeded_db):
    assert_matched(index, seeded_db, "calpol 250", "PCM250S-60", method="strength")


def test_strength_we_do_not_stock_is_not_found_with_suggestion(index, seeded_db):
    result = index.match("augmentin 375")
    assert result.status == MatchStatus.NOT_FOUND
    assert "AMC625-10" in option_skus(seeded_db, result)  # "we have 625"


# --- typos (fuzzy) ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "sku"),
    [
        ("azitromycin 500", "AZI500-3"),
        ("pantoprazol 40", "PAN40-15"),
        ("combiflan", "IBUPCM-20"),
        ("otrivn", "XYL01-10"),
        ("montair lcc", "MLC-10"),
    ],
)
def test_typos_are_matched(index, seeded_db, text, sku):
    result = assert_matched(index, seeded_db, text, sku, method="fuzzy")
    assert result.score >= 85


@pytest.mark.parametrize(
    ("text", "expected_option"),
    [
        ("telma h", "TEL40-15"),  # Telma-H is a DIFFERENT combination product
        ("crocin advance", "PCM500-15"),  # extra words: ask, don't assume
        ("insulin", "INSG-3"),  # we stock only one insulin, but "insulin" is broad
    ],
)
def test_partial_matches_are_asked_not_assumed(index, seeded_db, text, expected_option):
    """Containing a brand name is not the same as being a typo of it."""
    result = index.match(text)
    assert result.status == MatchStatus.AMBIGUOUS, f"{text!r}: {result}"
    assert expected_option in option_skus(seeded_db, result)


def test_typo_without_strength_is_ambiguous(index, seeded_db):
    result = index.match("azitromycin")
    assert result.status == MatchStatus.AMBIGUOUS
    assert option_skus(seeded_db, result) == {"AZI500-3", "AZI250-6"}


# --- the strength guard -----------------------------------------------------------------


@pytest.mark.parametrize("text", ["azithromycin 100", "azitromycin 100", "pan 20", "telma 80"])
def test_never_matches_a_different_strength(index, seeded_db, text):
    result = index.match(text)
    assert result.status != MatchStatus.MATCHED, f"{text!r} wrongly matched {result.medicine}"


# --- nothing sensible ----------------------------------------------------------------


@pytest.mark.parametrize("text", ["xyzabc", "", "   ", "mg"])
def test_nonsense_is_not_found(index, text):
    assert index.match(text).status == MatchStatus.NOT_FOUND


def test_inactive_medicines_are_never_matched(seeded_db):
    medicine = seeded_db.scalars(select(Medicine).where(Medicine.sku == "PCM650-15")).one()
    medicine.is_active = False
    seeded_db.flush()

    result = MedicineIndex.from_db(seeded_db).match("dolo 650")
    assert result.medicine is None or result.medicine.medicine_id != medicine.id
    assert medicine.id not in {o.medicine_id for o in result.options}


# --- shape of the result ---------------------------------------------------------------


def test_result_is_json_serialisable(index):
    data = index.match("paracetamol").model_dump(mode="json")
    assert data["status"] == "AMBIGUOUS"
    assert {"medicine_id", "name"} <= set(data["options"][0])


def test_convenience_function(seeded_db):
    assert match_medicine(seeded_db, "dolo 650").status == MatchStatus.MATCHED
