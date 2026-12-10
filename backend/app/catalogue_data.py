"""Load and validate the demo catalogue (backend/data/catalogue.yaml) and the
ingredient map (knowledge_base/ingredient_map.yaml).

Any mistake in the YAML files (unknown category, duplicate alias, price above MRP,
ingredient missing from the map, misspelled field name...) raises an error here,
before the data ever reaches the database. Used by the seed script and tests.
"""

from collections import Counter
from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.enums import Category, MedicineForm

BACKEND_DIR = Path(__file__).resolve().parent.parent
CATALOGUE_PATH = BACKEND_DIR / "data" / "catalogue.yaml"
INGREDIENT_MAP_PATH = BACKEND_DIR.parent / "knowledge_base" / "ingredient_map.yaml"


def normalize_name(text: str) -> str:
    """Lowercase, trim and collapse spaces: '  Dolo   650 ' -> 'dolo 650'."""
    return " ".join(text.lower().split())


class _Strict(BaseModel):
    # extra="forbid": a misspelled key in the YAML (e.g. 'catgory') is an error, not ignored.
    model_config = ConfigDict(extra="forbid", frozen=True)


class IngredientInfo(_Strict):
    name: str
    label_name: str | None  # None = no US label expected
    synonyms: list[str] = []

    @field_validator("name", "label_name")
    @classmethod
    def must_be_normalized(cls, value: str | None) -> str | None:
        if value is not None and value != normalize_name(value):
            raise ValueError(f"must be lowercase with single spaces: {value!r}")
        return value


class IngredientRef(_Strict):
    name: str
    strength: str


class CatalogueMedicine(_Strict):
    sku: str
    name: str
    generic_name: str
    strength: str | None
    form: MedicineForm
    pack_size: str
    composition: str
    category: Category
    unit_price: Decimal = Field(gt=0, decimal_places=2)
    mrp: Decimal = Field(gt=0, decimal_places=2)
    gst_rate: Decimal = Field(default=Decimal("5"), ge=0, le=28)
    ingredients: list[IngredientRef] = Field(min_length=1)
    aliases: list[str] = Field(min_length=2)

    @field_validator("aliases")
    @classmethod
    def aliases_normalized_and_unique(cls, aliases: list[str]) -> list[str]:
        for alias in aliases:
            if alias != normalize_name(alias):
                raise ValueError(f"alias must be lowercase with single spaces: {alias!r}")
        duplicates = [a for a, n in Counter(aliases).items() if n > 1]
        if duplicates:
            raise ValueError(f"duplicate aliases: {duplicates}")
        return aliases

    @model_validator(mode="after")
    def price_not_above_mrp(self) -> "CatalogueMedicine":
        if self.unit_price > self.mrp:
            raise ValueError(f"{self.sku}: unit_price {self.unit_price} > mrp {self.mrp}")
        return self


class Catalogue(_Strict):
    medicines: list[CatalogueMedicine]
    ingredients: dict[str, IngredientInfo]  # keyed by ingredient name

    @model_validator(mode="after")
    def cross_checks(self) -> "Catalogue":
        _fail_on_duplicates("sku", [m.sku for m in self.medicines])
        _fail_on_duplicates("name", [normalize_name(m.name) for m in self.medicines])
        _fail_on_duplicates("alias", [a for m in self.medicines for a in m.aliases])

        unknown = sorted(
            {ref.name for m in self.medicines for ref in m.ingredients} - set(self.ingredients)
        )
        if unknown:
            raise ValueError(f"ingredients missing from ingredient_map.yaml: {unknown}")
        return self

    def by_category(self) -> dict[Category, list[CatalogueMedicine]]:
        groups: dict[Category, list[CatalogueMedicine]] = {}
        for medicine in self.medicines:
            groups.setdefault(medicine.category, []).append(medicine)
        return groups


def _fail_on_duplicates(field: str, values: list[str]) -> None:
    duplicates = sorted(v for v, n in Counter(values).items() if n > 1)
    if duplicates:
        raise ValueError(f"duplicate {field} values: {duplicates}")


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        return yaml.safe_load(file)


def load_ingredient_map(path: Path = INGREDIENT_MAP_PATH) -> dict[str, IngredientInfo]:
    items = [IngredientInfo(**row) for row in _read_yaml(path)["ingredients"]]
    _fail_on_duplicates("ingredient", [i.name for i in items])
    return {item.name: item for item in items}


def load_catalogue(
    catalogue_path: Path = CATALOGUE_PATH,
    ingredient_map_path: Path = INGREDIENT_MAP_PATH,
) -> Catalogue:
    """Read both YAML files and return validated data (raises on any problem)."""
    rows = _read_yaml(catalogue_path)["medicines"]
    return Catalogue(
        medicines=[CatalogueMedicine(**row) for row in rows],
        ingredients=load_ingredient_map(ingredient_map_path),
    )
