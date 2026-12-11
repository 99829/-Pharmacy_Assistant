"""Answers for medicine questions: safety first, then retrieve, then a cited answer.

The LLM may only use the numbered sources; every sentence must end with [n].
If citations are missing or invalid, retry once, then quote the top source.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Ingredient, Medicine, MedicineIngredient
from app.kb import SECTION_TITLES
from app.kb.search import Hit, retrieve

# --------------------------------------------------------------------------- safety

EMERGENCY = re.compile(
    r"\b(overdose|over dose|poison\w*|suicid\w*|unconscious|behosh|can'?t breathe|not breathing|"
    r"saans nahi|seizure|fits|zyada (kha|pi) li\w*|too many (tablets|pills)|anaphyla\w*)\b", re.I)
PATIENT_DOSE = re.compile(
    r"\b(my|mere|meri|mera|patient|bachch?[ae]|child|son|daughter|beta|beti|baby|wife|husband|papa|mummy)\b"
    r".*\b(how much|kitn[ia]|dose|mg|tablets?|kitni goli)\b|\b\d+\s*(kg|saal|years?|yrs?)\b", re.I)
DIAGNOSIS = re.compile(r"\b(what (disease|illness)|kya bimari|diagnos\w*|which medicine should (he|she|i) take)\b", re.I)

DISCLAIMER = "ℹ️ From US FDA labels / our notes. Check the Indian pack insert. Not a substitute for a doctor's advice."


def safety_reply(text: str) -> str | None:
    if EMERGENCY.search(text):
        return ("🚨 This sounds like an emergency. Please call *108* or take the person to the nearest "
                "hospital immediately. Do not wait for chat advice.")
    if DIAGNOSIS.search(text):
        return ("I can't diagnose or choose a treatment. Please consult a doctor. I can share label "
                "information about a specific medicine, e.g. *azee side effects*.")
    if PATIENT_DOSE.search(text):
        return ("I can't suggest a dose for a specific person. Please follow the doctor's prescription. "
                "I can share the *label's* dosing text if you ask, e.g. *dolo 650 dosage*.")
    return None


# --------------------------------------------------------------------------- retrieval helpers

INFO_SECTIONS = {
    "USES": ["USES"], "DOSAGE": ["DOSAGE"], "SIDE_EFFECTS": ["SIDE_EFFECTS", "WARNINGS"],
    "CONTRAINDICATIONS": ["CONTRAINDICATIONS", "WARNINGS"], "WARNINGS": ["WARNINGS", "CONTRAINDICATIONS"],
    "INTERACTIONS": ["INTERACTIONS", "WARNINGS"], "STORAGE": ["STORAGE"],
    "SPECIAL_POPULATIONS": ["SPECIAL_POPULATIONS", "WARNINGS"],
}
QUERY_HINTS = {
    "USES": "indications and usage, used to treat", "DOSAGE": "dosage and administration, recommended dose",
    "SIDE_EFFECTS": "adverse reactions, side effects, most common", "CONTRAINDICATIONS": "contraindications, do not use",
    "WARNINGS": "warnings and precautions", "INTERACTIONS": "drug interactions, taken with",
    "STORAGE": "storage, store at temperature", "SPECIAL_POPULATIONS": "pregnancy, lactation, pediatric, geriatric use",
}


def ingredients_of(db: Session, medicines: list[Medicine]) -> list[Ingredient]:
    seen: dict[int, Ingredient] = {}
    for m in medicines:
        for mi in db.scalars(select(MedicineIngredient).where(MedicineIngredient.medicine_id == m.id)
                             .options(selectinload(MedicineIngredient.ingredient))):
            seen.setdefault(mi.ingredient.id, mi.ingredient)
    return list(seen.values())


def build_query(question: str, ingredients: list[Ingredient], info_types: list[str]) -> str:
    names = " ".join((i.label_name or i.name) for i in ingredients)
    hints = " ".join(QUERY_HINTS[t] for t in info_types if t in QUERY_HINTS)
    return f"{names} {hints} {question}".strip()


# --------------------------------------------------------------------------- generation

PROMPT = """You answer questions from pharmacy owners in India about medicines.
Use ONLY the numbered sources below. End EVERY sentence with its source number, like [2].
If the sources don't answer the question, reply exactly: NOT_FOUND
Never diagnose and never give a dose for a specific patient.
Answer in the user's language (English, or Hinglish if they wrote Hinglish), at most 6 short lines, plain text.

Question: {question}

Sources:
{sources}"""

Generator = Callable[[str], tuple[str, dict[str, Any]]]


def llm_generate(prompt: str) -> tuple[str, dict[str, Any]]:
    from app.agent.llm import get_chat_model

    started = time.perf_counter()
    msg = get_chat_model().invoke([("human", prompt)])
    meta = getattr(msg, "usage_metadata", None) or {}
    return str(msg.content).strip(), {"input_tokens": meta.get("input_tokens", 0),
                                      "output_tokens": meta.get("output_tokens", 0),
                                      "llm_ms": round((time.perf_counter() - started) * 1000)}


def citations_ok(answer: str, n_sources: int) -> bool:
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", answer) if len(s.strip()) > 3]
    cited = [re.findall(r"\[(\d+)\]", s) for s in sentences]
    return bool(sentences) and all(c and all(1 <= int(n) <= n_sources for n in c) for c in cited)


def _source_line(i: int, h: Hit) -> str:
    date = f", {h.label_date}" if h.label_date else ""
    return f"[{i}] {h.title} · {SECTION_TITLES.get(h.section, h.section)}{date}"


def grounded_answer(question: str, hits: list[Hit], generate: Generator) -> tuple[str | None, dict[str, Any]]:
    """Returns (answer with [n] citations, usage) or (None, usage) when the sources don't answer it."""
    sources = "\n\n".join(f"[{i}] ({h.ingredient_key} · {h.section}) {h.text}" for i, h in enumerate(hits, 1))
    usage: dict[str, Any] = {"attempts": 0}
    for _ in range(2):
        usage["attempts"] += 1
        text, u = generate(PROMPT.format(question=question, sources=sources))
        for k, v in u.items():
            usage[k] = usage.get(k, 0) + v if isinstance(v, int) else v
        if text.strip() == "NOT_FOUND":
            return None, usage
        if citations_ok(text, len(hits)):
            return text, usage
    usage["fallback"] = "quoted top source"
    body = hits[0].text.split("\n", 1)[-1]
    return f"{' '.join(body.split()[:60])}… [1]", usage


def format_answer(answer: str, hits: list[Hit], footer: str = "") -> str:
    used = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer)} or {1})
    sources = "\n".join(_source_line(i, hits[i - 1]) for i in used if i <= len(hits))
    return f"{answer}\n\n📄 Sources:\n{sources}\n{DISCLAIMER}" + (f"\n\n{footer}" if footer else "")


# --------------------------------------------------------------------------- special flows (no LLM)

def composition_answer(medicines: list[Medicine], db: Session) -> str:
    lines = []
    for m in medicines:
        parts = db.execute(select(Ingredient.name, MedicineIngredient.strength).join(MedicineIngredient)
                           .where(MedicineIngredient.medicine_id == m.id)).all()
        lines.append(f"• *{m.name}*: " + " + ".join(f"{n.title()} {s}" for n, s in parts))
    return "🧪 Composition (from our catalogue):\n" + "\n".join(lines)


def substitutes(db: Session, medicine: Medicine) -> list[Medicine]:
    """Same active ingredients (same strengths first), active and in stock. Pure DB lookup."""
    target = {(i, s) for i, s in db.execute(select(MedicineIngredient.ingredient_id, MedicineIngredient.strength)
                                            .where(MedicineIngredient.medicine_id == medicine.id))}
    target_ids = {i for i, _ in target}
    found = []
    for other in db.scalars(select(Medicine).where(Medicine.is_active.is_(True), Medicine.id != medicine.id)):
        parts = {(i, s) for i, s in db.execute(select(MedicineIngredient.ingredient_id, MedicineIngredient.strength)
                                               .where(MedicineIngredient.medicine_id == other.id))}
        if {i for i, _ in parts} == target_ids:
            found.append((parts != target, other.stock <= 0, other))  # exact strength + in stock first
    return [m for *_, m in sorted(found, key=lambda x: (x[0], x[1], x[2].name))]


def find_by_use(db: Session, condition: str, limit: int = 5) -> tuple[list[tuple[Medicine, Hit]], list[Hit]]:
    """Medicines we stock whose label USES match the condition (best label match first)."""
    hits = retrieve(db, f"used to treat {condition}", sections=["USES"], k=8)
    picked: list[tuple[Medicine, Hit]] = []
    seen: set[int] = set()
    for hit in hits:
        meds = db.scalars(select(Medicine).join(MedicineIngredient).join(Ingredient)
                          .where(Ingredient.name == hit.ingredient_key, Medicine.is_active.is_(True),
                                 Medicine.stock > 0).order_by(Medicine.name))
        for m in meds:
            if m.id not in seen and len(picked) < limit:
                seen.add(m.id)
                picked.append((m, hit))
    return picked, hits
