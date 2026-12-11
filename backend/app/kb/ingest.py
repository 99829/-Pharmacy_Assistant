"""Offline ingestion: fetch -> clean -> split by section -> chunk -> store -> embed."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Ingredient, KbChunk, KbDocument, utcnow
from app.kb import SECTION_TITLES, SECTIONS

BACKEND = Path(__file__).resolve().parents[2]
RAW_DIR = BACKEND / "data" / "raw_labels"
NOTES_DIR = BACKEND.parent / "knowledge_base" / "notes"
OPENFDA = "https://api.fda.gov/drug/label.json"

# openFDA field -> our section (Rx and OTC "Drug Facts" labels)
FIELD_MAP = {
    "USES": ["indications_and_usage", "purpose"],
    "DOSAGE": ["dosage_and_administration"],
    "CONTRAINDICATIONS": ["contraindications", "do_not_use"],
    "WARNINGS": ["boxed_warning", "warnings_and_cautions", "warnings", "stop_use"],
    "SIDE_EFFECTS": ["adverse_reactions"],
    "INTERACTIONS": ["drug_interactions", "ask_doctor_or_pharmacist"],
    "SPECIAL_POPULATIONS": ["use_in_specific_populations", "pregnancy", "pediatric_use", "geriatric_use",
                            "pregnancy_or_breast_feeding"],
    "STORAGE": ["storage_and_handling", "how_supplied"],
}
CHUNK_WORDS, OVERLAP_WORDS, MAX_SECTION_WORDS = 250, 40, 2500


# --------------------------------------------------------------------------- fetch

def fetch_label(label_name: str, *, refresh: bool = False) -> dict | None:
    """Best openFDA label for an ingredient, cached in data/raw_labels/ (re-runs are offline)."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache = RAW_DIR / f"{label_name.replace(' ', '_')}.json"
    if cache.exists() and not refresh:
        results = json.loads(cache.read_text(encoding="utf-8"))
    else:
        params = {"search": f'openfda.generic_name:"{label_name}"', "limit": 20}
        if key := get_settings().openfda_api_key:
            params["api_key"] = key.get_secret_value()
        results = []
        for attempt in range(3):
            r = httpx.get(OPENFDA, params=params, timeout=30)
            if r.status_code == 404:  # openFDA's "no matches"
                break
            if r.status_code == 200:
                results = r.json().get("results", [])
                break
            time.sleep(2 ** attempt)
        cache.write_text(json.dumps(results), encoding="utf-8")
        time.sleep(0.3)  # be polite to the free API
    return _best_label(results, label_name) if results else None


def _best_label(results: list[dict], label_name: str) -> dict:
    """Prefer single-ingredient, then oral, then most sections, then newest."""
    def score(label: dict) -> tuple:
        names = [n.lower() for n in label.get("openfda", {}).get("generic_name", [])]
        single = any(n.split(" and ")[0].startswith(label_name) and " and " not in n for n in names)
        sections = sum(any(f in label for f in fields) for fields in FIELD_MAP.values())
        oral = "ORAL" in label.get("openfda", {}).get("route", [])  # pharmacies sell tablets/syrups, not injections
        return (single, oral, sections, label.get("effective_time", ""))
    return max(results, key=score)


# --------------------------------------------------------------------------- clean + split + chunk

def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)  # HTML tags
    text = re.sub(r"\(\s*\d+(\.\d+)*\s*\)", "", text)  # cross-refs like (5.2)
    text = re.sub(r"^\s*\d+(\.\d+)*\s+[A-Z][A-Z &,/-]{3,}\s+", "", text)  # leading "6 ADVERSE REACTIONS"
    return re.sub(r"\s+", " ", text).strip()


def split_sections(label: dict) -> dict[str, str]:
    out = {}
    for section, fields in FIELD_MAP.items():
        parts = [clean(" ".join(label[f])) for f in fields if label.get(f)]
        text = " ".join(p for p in parts if p)
        if text:
            out[section] = " ".join(text.split()[:MAX_SECTION_WORDS])  # very long tables add noise
    return out


def chunk(text: str, heading: str) -> list[str]:
    """~250-word chunks on sentence boundaries, 40-word overlap, heading on top of each."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z(])", text)
    chunks, current = [], []
    for sentence in sentences:
        current.append(sentence)
        if sum(len(s.split()) for s in current) >= CHUNK_WORDS:
            chunks.append(" ".join(current))
            tail, words = [], 0
            for s in reversed(current):  # carry the last sentences over as overlap
                if words + len(s.split()) > OVERLAP_WORDS:
                    break
                tail.insert(0, s)
                words += len(s.split())
            current = tail
    if current and (not chunks or " ".join(current) not in chunks[-1]):
        chunks.append(" ".join(current))
    return [f"{heading}\n{c}" for c in chunks if len(c.split()) > 5]


# --------------------------------------------------------------------------- store

@dataclass
class DocInput:
    ingredient_key: str
    source: str
    title: str
    url: str | None
    label_date: str | None
    sections: dict[str, str]


def upsert_document(db: Session, doc: DocInput) -> str:
    """Store a document and its chunks. Returns 'new', 'updated' or 'unchanged'."""
    content_hash = hashlib.sha256(json.dumps(doc.sections, sort_keys=True).encode()).hexdigest()
    query = select(KbDocument).where(KbDocument.ingredient_key == doc.ingredient_key, KbDocument.source == doc.source)
    if doc.source == "MANUAL":  # one FDA label per ingredient; several notes allowed
        query = query.where(KbDocument.title == doc.title)
    existing = db.scalar(query.order_by(KbDocument.id.desc()))
    if existing and existing.content_hash == content_hash:
        return "unchanged"
    if existing:
        db.delete(existing)
        db.flush()
    row = KbDocument(ingredient_key=doc.ingredient_key, source=doc.source, title=doc.title, url=doc.url,
                     label_date=doc.label_date, content_hash=content_hash, fetched_at=utcnow())
    name = doc.ingredient_key.title()
    for section in SECTIONS:
        if text := doc.sections.get(section):
            for i, piece in enumerate(chunk(text, f"{name}: {SECTION_TITLES[section]}")):
                row.chunks.append(KbChunk(ingredient_key=doc.ingredient_key, section=section, chunk_index=i, text=piece))
    db.add(row)
    db.flush()
    return "updated" if existing else "new"


def label_document(ingredient: Ingredient, label: dict) -> DocInput:
    set_id = label.get("set_id")
    eff = label.get("effective_time", "")
    brand = (label.get("openfda", {}).get("brand_name") or [""])[0]
    return DocInput(
        ingredient_key=ingredient.name, source="FDA_LABEL",
        title=f"US FDA label: {ingredient.label_name.title()}" + (f" ({brand})" if brand else ""),
        url=f"https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid={set_id}" if set_id else None,
        label_date=f"{eff[:4]}-{eff[4:6]}-{eff[6:8]}" if len(eff) >= 8 else None,
        sections=split_sections(label),
    )


def load_notes() -> list[DocInput]:
    """knowledge_base/notes/*.md with front-matter: ingredient, section, title."""
    docs = []
    for path in sorted(NOTES_DIR.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.S)
        if not match:
            continue
        meta, body = yaml.safe_load(match.group(1)), match.group(2).strip()
        docs.append(DocInput(ingredient_key=meta["ingredient"], source="MANUAL",
                             title=meta.get("title", f"Note: {path.stem}"), url=None,
                             label_date=str(meta.get("date", "")) or None,
                             sections={meta.get("section", "USES"): body}))
    return docs


def embed_missing(db: Session, batch: int = 64) -> int:
    """Embed every chunk that has no vector yet."""
    from app.kb.search import embedder

    import numpy as np

    todo = list(db.scalars(select(KbChunk).where(KbChunk.embedding.is_(None))))
    model = embedder()
    for i in range(0, len(todo), batch):
        part = todo[i : i + batch]
        for row, vec in zip(part, model.passage_embed([c.text for c in part]), strict=True):
            vec = np.asarray(vec, dtype=np.float32)
            row.embedding = (vec / np.linalg.norm(vec)).tobytes()
        db.flush()
    return len(todo)
