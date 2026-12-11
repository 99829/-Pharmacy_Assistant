"""Medicine-information knowledge base (RAG).

ingest.py : openFDA labels + manual notes -> sections -> chunks -> embeddings (offline)
search.py : hybrid retrieval (embeddings + BM25, fused with RRF) + relevance gate
answer.py : safety rules, grounded answers with [n] citations, find-by-use, substitutes
"""

SECTIONS = ["USES", "DOSAGE", "CONTRAINDICATIONS", "WARNINGS", "SIDE_EFFECTS",
            "INTERACTIONS", "SPECIAL_POPULATIONS", "STORAGE"]
SECTION_TITLES = {
    "USES": "Uses", "DOSAGE": "Dosage", "CONTRAINDICATIONS": "Contraindications", "WARNINGS": "Warnings",
    "SIDE_EFFECTS": "Side effects", "INTERACTIONS": "Interactions",
    "SPECIAL_POPULATIONS": "Pregnancy, children & elderly", "STORAGE": "Storage",
}
