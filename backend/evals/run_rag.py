"""Retrieval eval + ablation: dense vs BM25 vs hybrid (no LLM calls, free).

    python -m evals.run_rag     (from backend/, after scripts.ingest_kb)

- Info questions: filtered to the medicine (like the agent), section must be FOUND by search.
  Hit@4 / MRR = is a chunk with the right ingredient + section in the top 4?
- Find-by-use: no filter, USES sections; hit = an expected ingredient in the top 4.
- Not-found: the relevance gate must block (no results).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from app.db.session import SessionLocal
from app.kb.search import MIN_SCORE, retrieve

HERE = Path(__file__).parent


def rank_of(hits, ok) -> int | None:
    return next((i for i, h in enumerate(hits, 1) if ok(h)), None)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cases = [json.loads(x) for x in (HERE / "rag_questions.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    table = {}
    with SessionLocal() as db:
        for mode in ("bm25", "dense", "hybrid"):
            ranks, refused, n_refuse, blocked = [], 0, 0, 0
            for c in cases:
                if c.get("not_found"):
                    n_refuse += 1
                    refused += not retrieve(db, c["q"], mode=mode)
                    continue
                if c.get("use"):
                    hits = retrieve(db, f"used to treat {c['q']}", sections=["USES"], mode=mode, gate=False)
                    ranks.append(rank_of(hits, lambda h: h.ingredient_key in c["ing_any"]))
                else:
                    hits = retrieve(db, c["q"], ingredient_keys=[c["ing"]], mode=mode, gate=False)
                    ranks.append(rank_of(hits, lambda h: h.section == c["section"]))
                if not c.get("use"):
                    blocked += not retrieve(db, c["q"], ingredient_keys=[c["ing"]], mode=mode)
            hit4 = sum(r is not None for r in ranks) / len(ranks)
            mrr = sum(1 / r for r in ranks if r) / len(ranks)
            table[mode] = {"hit@4": round(hit4, 3), "mrr": round(mrr, 3), "gate_refusals": f"{refused}/{n_refuse}", "gate_wrong_blocks": blocked}
    print(f"{'mode':<8} {'Hit@4':>6} {'MRR':>6}  gate: refused off-topic / wrongly blocked real (min cosine {MIN_SCORE})")
    for mode, r in table.items():
        print(f"{mode:<8} {r['hit@4']:>6} {r['mrr']:>6}  {r['gate_refusals']} / {r['gate_wrong_blocks']}")
    out = HERE / "results" / f"rag-{datetime.now():%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps({"cases": len(cases), "results": table}, indent=2), encoding="utf-8")
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
