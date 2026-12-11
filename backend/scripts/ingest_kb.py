"""Build the medicine knowledge base.

    python -m scripts.ingest_kb                 # all catalogue ingredients (cached labels re-used)
    python -m scripts.ingest_kb --refresh       # re-download labels from openFDA
    python -m scripts.ingest_kb --only azithromycin
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter

from sqlalchemy import func, select

from app.db.models import Ingredient, KbChunk, KbDocument
from app.db.session import SessionLocal
from app.kb.ingest import embed_missing, fetch_label, label_document, load_notes, upsert_document


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--refresh", action="store_true", help="re-download labels")
    parser.add_argument("--only", help="one ingredient name, e.g. azithromycin")
    args = parser.parse_args()

    results: Counter = Counter()
    missing: list[str] = []
    with SessionLocal() as db:
        query = select(Ingredient).order_by(Ingredient.name)
        if args.only:
            query = query.where(Ingredient.name == args.only.lower())
        for ing in db.scalars(query):
            if not ing.label_name:
                missing.append(f"{ing.name} (no US label)")
                continue
            label = fetch_label(ing.label_name, refresh=args.refresh)
            if label is None:
                missing.append(f"{ing.name} (not found on openFDA)")
                continue
            status = upsert_document(db, label_document(ing, label))
            results[status] += 1
            print(f"  {status:<9} {ing.name}")
        for note in load_notes():
            status = upsert_document(db, note)
            results[status] += 1
            print(f"  {status:<9} note: {note.title}")
        print("Embedding new chunks…")
        embedded = embed_missing(db)
        db.commit()

        docs = db.scalar(select(func.count(KbDocument.id)))
        chunks = db.scalar(select(func.count(KbChunk.id)))
        covered = set(db.scalars(select(KbDocument.ingredient_key).distinct()))
    print(f"\n✅ Documents: {docs}  chunks: {chunks}  newly embedded: {embedded}  ({dict(results)})")
    print(f"   Ingredients covered: {len(covered)}")
    if missing:
        uncovered = [m for m in missing if m.split(" (")[0] not in covered]
        print(f"   No source ({len(uncovered)}): " + ", ".join(uncovered))
    return 0


if __name__ == "__main__":
    sys.exit(main())
