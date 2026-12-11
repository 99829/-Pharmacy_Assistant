"""Medicine matching: turn what a pharmacy types into a catalogue medicine.

No LLM here. The agent's LLM extracts the raw name ("dolo 650"); this service
decides which product it means, in four steps (first hit wins):

    1. exact     an alias, product name or SKU          "dolo 650", "PCM650-15"
    2. family    a generic name or brand without        "paracetamol", "azee"
                 strength -> one product, or ASK
    3. strength  brand/generic + a strength we stock    "dolo 500" -> Paracetamol 500mg
                 under the same ingredient(s)
    4. fuzzy     typos (rapidfuzz)                      "azitromycin 500"

Golden rule: never silently pick a different strength. If the text contains a
number, only products with that number in their strength can be chosen.
When unsure the result is AMBIGUOUS (bot asks) or NOT_FOUND (bot says so).
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel
from rapidfuzz import fuzz, process
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Medicine, MedicineIngredient

# Fuzzy thresholds (0-100), tuned with tests/test_matching.py
AUTO_MATCH_SCORE = 85  # at or above: accept, if clearly ahead of the next product
CLEAR_LEAD = 5  # the winner must beat the runner-up product by this much
MAYBE_SCORE = 75  # at or above: offer as "did you mean...?"
SUGGEST_SCORE = 60  # at or above: list as a suggestion on NOT_FOUND
MAX_OPTIONS = 5

# ---------------------------------------------------------------------------
# Text normalisation
# ---------------------------------------------------------------------------

NOISE_WORDS = {
    "tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "capsules",
    "strip", "strips", "pack", "packs", "packet", "packets", "box", "boxes",
    "bottle", "bottles", "unit", "units", "pcs", "pc", "nos",
    "mg", "mcg", "ml", "iu",
}  # fmt: skip
_UNIT_STUCK_TO_NUMBER = re.compile(r"(\d)(mg|mcg|ml|iu)\b")
_SEPARATORS = re.compile(r"[-/,()+:;%_*]")
_STRAY_DOT = re.compile(r"(?<!\d)\.|\.(?!\d)")  # keep dots only inside numbers (0.1)
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")


def normalize(text: str) -> str:
    """'Dolo-650mg Tablets' -> 'dolo 650'. Applied to BOTH the catalogue and user text."""
    text = text.lower()
    text = _UNIT_STUCK_TO_NUMBER.sub(r"\1 \2", text)
    text = _SEPARATORS.sub(" ", text)
    text = _STRAY_DOT.sub(" ", text)
    return " ".join(word for word in text.split() if word not in NOISE_WORDS)


def _numbers(normalized: str) -> frozenset[str]:
    return frozenset(word for word in normalized.split() if _NUMBER.match(word))


def _stem(normalized: str) -> str:
    """The words without numbers: 'dolo 650' -> 'dolo'."""
    return " ".join(word for word in normalized.split() if not _NUMBER.match(word))


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


class MatchStatus(StrEnum):
    MATCHED = "MATCHED"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"


class MedicineRef(BaseModel):
    medicine_id: int
    name: str


class MatchResult(BaseModel):
    query: str
    status: MatchStatus
    medicine: MedicineRef | None = None  # set when MATCHED
    options: list[MedicineRef] = []  # AMBIGUOUS: choices; NOT_FOUND: suggestions
    method: Literal["exact", "family", "strength", "fuzzy"] | None = None
    score: float | None = None  # fuzzy score, 0-100
    reason: str | None = None


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Product:
    id: int
    name: str
    numbers: frozenset[str]  # strength numbers, e.g. {"500", "125"}
    ingredients: frozenset[str]  # ingredient names, e.g. {"amoxicillin", "clavulanic acid"}


class MedicineIndex:
    """Lookup tables for all ACTIVE medicines. Build once, match many times."""

    def __init__(self, medicines: list[Medicine]) -> None:
        self.products: dict[int, _Product] = {}
        self.keys: dict[str, set[int]] = defaultdict(set)  # normalized alias/name/sku -> ids
        self.stems: dict[str, set[int]] = defaultdict(set)  # key without numbers -> ids
        self.generics: dict[str, set[int]] = defaultdict(set)  # single-ingredient generic -> ids
        self.by_ingredients: dict[frozenset[str], set[int]] = defaultdict(set)

        for med in medicines:
            ingredients = frozenset(link.ingredient.name for link in med.ingredients)
            product = _Product(
                id=med.id,
                name=med.name,
                numbers=_numbers(normalize(f"{med.name} {med.strength or ''}")),
                ingredients=ingredients,
            )
            self.products[med.id] = product
            self.by_ingredients[ingredients].add(med.id)

            for raw in [med.name, med.sku, *(a.alias for a in med.aliases)]:
                key = normalize(raw)
                if key:
                    self.keys[key].add(med.id)
                    if _stem(key):
                        self.stems[_stem(key)].add(med.id)

            if len(ingredients) == 1:  # "paracetamol" should not offer Combiflam
                link = med.ingredients[0].ingredient
                for name in [med.generic_name, link.name, *(link.synonyms or [])]:
                    self.generics[normalize(name)].add(med.id)

        self._fuzzy_keys = list(self.keys)

    @classmethod
    def from_db(cls, db: Session) -> "MedicineIndex":
        medicines = db.scalars(
            select(Medicine)
            .where(Medicine.is_active.is_(True))
            .options(
                selectinload(Medicine.aliases),
                selectinload(Medicine.ingredients).selectinload(MedicineIngredient.ingredient),
            )
        ).all()
        return cls(list(medicines))

    # --- helpers ---------------------------------------------------------------

    def _refs(self, ids) -> list[MedicineRef]:
        products = sorted((self.products[i] for i in ids), key=lambda p: p.name)
        return [MedicineRef(medicine_id=p.id, name=p.name) for p in products][:MAX_OPTIONS]

    def _matched(self, query: str, med_id: int, method, score=None) -> MatchResult:
        return MatchResult(
            query=query,
            status=MatchStatus.MATCHED,
            medicine=self._refs([med_id])[0],
            method=method,
            score=score,
        )

    def _ambiguous(self, query: str, ids, reason: str) -> MatchResult:
        return MatchResult(
            query=query, status=MatchStatus.AMBIGUOUS, options=self._refs(ids), reason=reason
        )

    def _not_found(self, query: str, reason: str, suggestions=()) -> MatchResult:
        return MatchResult(
            query=query,
            status=MatchStatus.NOT_FOUND,
            options=self._refs(suggestions),
            reason=reason,
        )

    # --- the four steps ----------------------------------------------------------

    def match(self, text: str) -> MatchResult:
        query = normalize(text)
        if not query:
            return self._not_found(text, "Nothing to match")
        numbers, stem = _numbers(query), _stem(query)

        # 1. exact
        if query in self.keys:
            ids = self.keys[query]
            if len(ids) == 1:
                return self._matched(text, next(iter(ids)), "exact")
            return self._ambiguous(text, ids, f"Several products are called '{text}'")

        # 2 + 3. family (brand or generic name), then pick the strength
        family = self.stems.get(stem, set()) | self.generics.get(stem, set())
        if family:
            if not numbers:
                if len(family) == 1:
                    return self._matched(text, next(iter(family)), "family")
                return self._ambiguous(text, family, f"Which '{text}' do you mean?")

            # Same ingredient(s) as the family, with the requested strength.
            relatives = set().union(
                *(self.by_ingredients[self.products[i].ingredients] for i in family)
            )
            with_strength = {i for i in relatives if numbers <= self.products[i].numbers}
            if len(with_strength) == 1:
                return self._matched(text, next(iter(with_strength)), "strength")
            if with_strength:
                return self._ambiguous(text, with_strength, f"Which '{text}' do you mean?")
            return self._not_found(
                text, f"We don't stock '{stem}' in strength {', '.join(sorted(numbers))}", relatives
            )

        # 4. fuzzy (typos), with the strength guard
        return self._fuzzy(text, query, numbers)

    def _fuzzy(self, text: str, query: str, numbers: frozenset[str]) -> MatchResult:
        # Two scores per product:
        #   best   WRatio: generous (also rewards partial matches) -> used to RANK suggestions
        #   whole  ratio : whole-text similarity -> must be high to AUTO-MATCH.
        # "telma h" CONTAINS "telma" (WRatio 95) but is not a typo of it (ratio 83):
        # Telma-H is a different product, so we ask instead of assuming.
        best: dict[int, float] = {}
        whole: dict[int, float] = {}
        for key, score, _ in process.extract(
            query, self._fuzzy_keys, scorer=fuzz.WRatio, limit=40, score_cutoff=SUGGEST_SCORE
        ):
            for med_id in self.keys[key]:
                if numbers and not numbers <= self.products[med_id].numbers:
                    continue  # strength guard: never offer a different strength
                best[med_id] = max(best.get(med_id, 0.0), score)
                whole[med_id] = max(whole.get(med_id, 0.0), fuzz.ratio(query, key))

        if not best:
            return self._not_found(text, f"No product matches '{text}'")

        ranked = sorted(best.items(), key=lambda item: item[1], reverse=True)
        top_id, top_score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0

        is_typo = whole[top_id] >= AUTO_MATCH_SCORE
        if is_typo and top_score >= AUTO_MATCH_SCORE and top_score - runner_up >= CLEAR_LEAD:
            return self._matched(text, top_id, "fuzzy", round(whole[top_id], 1))
        if top_score >= MAYBE_SCORE:
            close = [i for i, s in ranked if s >= max(MAYBE_SCORE, top_score - CLEAR_LEAD)]
            return self._ambiguous(text, close, f"Did you mean one of these for '{text}'?")
        return self._not_found(
            text, f"No product matches '{text}'", [i for i, _ in ranked[:3]]
        )


def match_medicine(db: Session, text: str) -> MatchResult:
    """One-off match. For many matches, build MedicineIndex.from_db(db) once and reuse it."""
    return MedicineIndex.from_db(db).match(text)
