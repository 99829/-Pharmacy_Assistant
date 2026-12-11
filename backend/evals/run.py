"""Agent eval v1: run the real LLM on 30 labelled messages.

    python -m evals.run            (from backend/)

Reports intent accuracy, item precision/recall (name + quantity) and latency,
and saves the full results to evals/results/<timestamp>.json.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from app.agent.understanding import fast_path, llm_understand
from app.catalogue_data import normalize_name

HERE = Path(__file__).parent


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cases = [json.loads(line) for line in (HERE / "cases.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    rows, latencies, tp, fp, fn = [], [], 0, 0, 0
    for case in cases:
        state = case.get("state", "IDLE")
        started = time.perf_counter()
        u = fast_path(case["text"], state == "AWAITING_CONFIRMATION")
        usage = {"fast_path": True}
        if u is None:
            u, usage = llm_understand(case["text"], f"state={state}")
        ms = round((time.perf_counter() - started) * 1000)
        latencies.append(ms)

        expected = {(normalize_name(n), q) for n, q in case.get("items", [])}
        got = {(normalize_name(i.raw_name), i.quantity) for i in u.items}
        if "items" in case:  # only score items where the case says what they are
            tp += len(expected & got)
            fp += len(got - expected)
            fn += len(expected - got)
        ok = u.intent == case["intent"]
        rows.append({"text": case["text"], "expected": case["intent"], "got": u.intent, "ok": ok,
                     "expected_items": sorted(expected), "got_items": sorted(got), "ms": ms, "usage": usage})
        print(f"{'✅' if ok else '❌'} {ms:>5} ms  {case['intent']:<13} {u.intent:<13} {case['text']}"
              + ("" if not case.get("items") or expected == got else f"   items: {sorted(got)}"))

    summary = {
        "model": __import__("app.config", fromlist=["x"]).get_settings().llm_model,
        "cases": len(cases),
        "intent_accuracy": round(sum(r["ok"] for r in rows) / len(rows), 3),
        "item_precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "item_recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "latency_ms_median": statistics.median(latencies),
        "latency_ms_p90": sorted(latencies)[int(len(latencies) * 0.9) - 1],
    }
    print("\n" + json.dumps(summary, indent=2))
    out = HERE / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
