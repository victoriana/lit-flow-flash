from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from orchestrator.main import evaluate_epigram  # noqa: E402
from orchestrator.trends import METRICS  # noqa: E402
from warm import CANON  # noqa: E402

DATASETS_DIR = REPO_ROOT / "datasets"
GOLD_STANDARD_FILE = DATASETS_DIR / "gold_standard.json"

BOOK_BY_ID_HINT = {
    "radcliffe": CANON[0],
    "udolpho": CANON[0],
    "gatsby": CANON[1],
    "fitzgerald": CANON[1],
}


def resolve_book(record: dict[str, Any]) -> dict[str, Any]:
    """Infer target canon book from record metadata or text/id hints."""
    hint = f"{record.get('book', '')} {record.get('id', '')} {record.get('text', '')}".lower()
    for key, book in BOOK_BY_ID_HINT.items():
        if key in hint:
            return book
    return CANON[1]


def load_gold_standard() -> list[dict[str, Any]]:
    """Load gold-standard records (supports {'records': [...]} or top-level list)."""
    payload = json.loads(GOLD_STANDARD_FILE.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return payload
    records = payload.get("records", [])
    return records if isinstance(records, list) else []


def run_single_eval(record: dict[str, Any], api_key: str) -> dict[str, Any]:
    """Evaluate a single gold-standard epigram/drabble record via evaluate_epigram."""
    record_id = str(record.get("id") or record.get("text_id") or "unknown")
    submission = str(record.get("text") or record.get("epigram") or record.get("drabble") or "")
    book = resolve_book(record)
    excerpt = str(
        record.get("excerpt")
        or record.get("source_passage")
        or f"Classic passage from {book['title']} by {book['author']}."
    )

    start = time.time()
    try:
        eval_res = evaluate_epigram(submission, excerpt, book, api_key)
    except Exception as exc:
        eval_res = {"scores": {}, "total_score": 0, "feedback": "", "error": str(exc)}
    elapsed = time.time() - start

    return {
        "id": record_id,
        "book": book["title"],
        "submission": submission,
        "expected_score": record.get("expected_score", record.get("expected")),
        "scores": eval_res.get("scores", {}),
        "total_score": eval_res.get("total_score", 0),
        "feedback": eval_res.get("feedback", ""),
        "error": eval_res.get("error"),
        "elapsed_seconds": round(elapsed, 2),
    }


def aggregate_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate 5-metric scores and totals across all evaluated records."""
    buckets: dict[str, list[float]] = {m: [] for m in (*METRICS, "total_score")}

    for r in results:
        if r.get("error"):
            continue
        scores = r.get("scores", {})
        for m in METRICS:
            val = scores.get(m)
            if isinstance(val, (int, float)):
                buckets[m].append(float(val))
        total = r.get("total_score")
        if isinstance(total, (int, float)):
            buckets["total_score"].append(float(total))

    aggregated: dict[str, Any] = {}
    for key, values in buckets.items():
        if values:
            aggregated[key] = {
                "mean": round(sum(values) / len(values), 2),
                "min": min(values),
                "max": max(values),
                "count": len(values),
            }

    total_elapsed = sum(r["elapsed_seconds"] for r in results)
    aggregated["total_elapsed_seconds"] = round(total_elapsed, 2)
    aggregated["avg_per_eval"] = round(total_elapsed / max(1, len(results)), 2)
    return aggregated


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        sys.stderr.write("Error: Set GEMINI_API_KEY environment variable.\n")
        return 1

    print("=" * 60)
    print("  lit-flow-flash — Eval Harness (Python)")
    print("=" * 60)

    records = load_gold_standard()
    print(f"\nLoaded {len(records)} gold-standard records from {GOLD_STANDARD_FILE.name}")

    results: list[dict[str, Any]] = []
    for i, record in enumerate(records, start=1):
        rec_id = record.get("id") or record.get("text_id") or f"record-{i}"
        print(f"\n[{i}/{len(records)}] Evaluating: {rec_id}")
        result = run_single_eval(record, api_key)
        results.append(result)
        if result["error"]:
            print(f"  Error: {result['error']}")
        else:
            print(f"  Total: {result['total_score']}/50 | Scores: {result['scores']}")

    aggregated = aggregate_results(results)
    print("\n" + "=" * 60)
    print("  AGGREGATED METRICS")
    print("=" * 60)
    for key, stats in aggregated.items():
        if isinstance(stats, dict):
            print(f"\n  {key}:")
            print(f"    Mean:  {stats['mean']:.1f}")
            print(f"    Min:   {stats['min']}")
            print(f"    Max:   {stats['max']}")
            print(f"    Count: {stats['count']}")
        else:
            print(f"\n  {key}: {stats:.2f}s")

    output_file = DATASETS_DIR / "eval_results.json"
    output_file.write_text(
        json.dumps(
            {
                "results": results,
                "aggregated": aggregated,
                "timestamp": time.time(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nResults saved to {output_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
