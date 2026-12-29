# eval-harness/run_eval.py
"""Batch evaluation harness — Python edition"""
import json
import os
import sys
import time
from pathlib import Path
from typing import List, Dict, Any

DATASETS_DIR = Path(__file__).parent.parent / "datasets"
GOLD_STANDARD_FILE = DATASETS_DIR / "gold_standard.json"

def load_gold_standard() -> List[Dict[str, Any]]:
    """Load gold-standard records for evaluation"""
    with open(GOLD_STANDARD_FILE) as f:
        return json.load(f)

def run_single_eval(record: Dict[str, Any]) -> Dict[str, Any]:
    """Run a single evaluation against the Python scoring engine"""
    from orchestrator.main import get_gemini_score  # Import scoring engine

    start = time.time()
    scores = get_gemini_score(record["drabble"], record["source_passage"])
    elapsed = time.time() - start

    return {
        "text_id": record["text_id"],
        "drabble": record["drabble"],
        "expected_scores": record.get("expected", {}),
        "actual_scores": scores,
        "elapsed_seconds": elapsed,
    }

def aggregate_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate eval results across all records"""
    metrics = {"style_alignment": [], "motif_recall": [], "creative_transposition": []}

    for r in results:
        for key in metrics:
            val = r["actual_scores"].get(key)
            if isinstance(val, (int, float)):
                metrics[key].append(val)

    aggregated = {}
    for key, values in metrics.items():
        if values:
            aggregated[key] = {
                "mean": sum(values) / len(values),
                "min": min(values),
                "max": max(values),
                "count": len(values),
            }

    total_elapsed = sum(r["elapsed_seconds"] for r in results)
    aggregated["total_elapsed_seconds"] = total_elapsed
    aggregated["avg_per_eval"] = total_elapsed / max(1, len(results))

    return aggregated

def main():
    """Run the full evaluation harness"""
    print("=" * 60)
    print("  lit-flow-flash — Eval Harness (Python)")
    print("=" * 60)

    records = load_gold_standard()
    print(f"\nLoading {len(records)} gold-standard records")

    results = []
    for i, record in enumerate(records):
        print(f"\n[{i+1}/{len(records)}] Evaluating: {record['text_id']}")
        result = run_single_eval(record)
        results.append(result)
        print(f"  Scores: {result['actual_scores']}")

    aggregated = aggregate_results(results)
    print("\n" + "=" * 60)
    print("  AGGREGATED METRICS")
    print("=" * 60)
    for key, stats in aggregated.items():
        if isinstance(stats, dict):
            print(f"\n  {key}:")
            print(f"    Mean: {stats['mean']:.1f}")
            print(f"    Min:  {stats['min']}")
            print(f"    Max:  {stats['max']}")
            print(f"    Count: {stats['count']}")
        else:
            print(f"\n  {key}: {stats:.2f}s")

    # Save results
    output_file = DATASETS_DIR / "eval_results.json"
    with open(output_file, "w") as f:
        json.dump({
            "results": results,
            "aggregated": aggregated,
            "timestamp": time.time(),
        }, f, indent=2)

    print(f"\nResults saved to {output_file}")

if __name__ == "__main__":
    main()
