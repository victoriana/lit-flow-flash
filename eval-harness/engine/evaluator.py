from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:
    import numpy as np
except ImportError:
    sys.stderr.write("numpy missing: pip install -r engine/requirements.txt\n")
    raise SystemExit(2)

DEFAULT_THRESHOLD = 0.6

@dataclass(frozen=True)
class RecordEvaluation:
    text_id: str
    density: float
    passed: bool

    @property
    def status(self) -> str:
        return "ok" if self.passed else "LOW"


@dataclass(frozen=True)
class EvaluationSummary:
    mean_density: float
    total_records: int
    below_threshold: int
    threshold: float
    results: list[RecordEvaluation]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mean_density": round(self.mean_density, 3),
            "records": self.total_records,
            "below_threshold": self.below_threshold,
            "threshold": self.threshold,
            "results": [
                {**asdict(r), "status": r.status} for r in self.results
            ],
        }


def lexical_density(text: str) -> float:
    tokens = [t for t in text.lower().split() if t.strip('.,!?;:"\'')]
    if not tokens:
        return 0.0
    long_tokens = sum(1 for t in tokens if len(t) > 3)
    return long_tokens / len(tokens)


def evaluate_records(
    records: list[dict[str, Any]],
    threshold: float = DEFAULT_THRESHOLD,
) -> EvaluationSummary:
    """Evaluate gold_standard.json records using the drabble/text_id schema."""
    if not records:
        return EvaluationSummary(
            mean_density=0.0,
            total_records=0,
            below_threshold=0,
            threshold=threshold,
            results=[],
        )

    # Support both new schema ("drabble") and legacy schema ("text")
    densities = np.array(
        [lexical_density(r.get("drabble") or r.get("text", "")) for r in records],
        dtype=float,
    )
    results = [
        RecordEvaluation(
            text_id=str(record.get("text_id") or record["id"]),
            density=float(density),
            passed=bool(density >= threshold),
        )
        for record, density in zip(records, densities)
    ]

    return EvaluationSummary(
        mean_density=float(densities.mean()),
        total_records=len(records),
        below_threshold=int(np.sum(densities < threshold)),
        threshold=threshold,
        results=results,
    )


def evaluate_file(
    path: Path,
    threshold: float = DEFAULT_THRESHOLD,
) -> EvaluationSummary:
    """Load gold_standard.json (list or {"records": [...]}) and evaluate."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload if isinstance(payload, list) else payload.get("records", [])
    return evaluate_records(records, threshold=threshold)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        sys.stderr.write("usage: evaluator.py <gold_standard.json>\n")
        return 64

    summary = evaluate_file(Path(args[0]))

    for item in summary.results:
        print(f"{item.text_id}: density={item.density:.3f} {item.status}")

    print(
        f"mean_density={summary.mean_density:.3f} "
        f"records={summary.total_records} "
        f"below_threshold={summary.below_threshold}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
