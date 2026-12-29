"""Session loading, metric aggregation, and closing trend summaries."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

METRICS = ("style_alignment", "motif_reuse", "precision", "concision", "originality")

def get_state_path(user_id: str | None = None) -> Path:
    uid = (user_id or os.getenv("USER_ID", "default")).strip() or "default"
    state_dir = Path(".state")
    state_dir.mkdir(parents=True, exist_ok=True)
    return state_dir / f"{uid}.json"

def load_sessions(user_id: str | None = None, strict_epigram_only: bool = True) -> list[dict[str, Any]]:
    path = get_state_path(user_id)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []

    sessions = data if isinstance(data, list) else data.get("sessions", [])
    if not isinstance(sessions, list):
        return []

    if strict_epigram_only:
        return [s for s in sessions if isinstance(s, dict) and s.get("form") == "epigram"]
    return [s for s in sessions if isinstance(s, dict)]

def append_session(record: dict[str, Any], user_id: str | None = None) -> Path:
    path = get_state_path(user_id)
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {"sessions": []}
    else:
        existing = {"sessions": []}

    if isinstance(existing, list):
        existing = {"user_id": user_id or os.getenv("USER_ID", "default"), "sessions": existing}
    if not isinstance(existing.get("sessions"), list):
        existing["sessions"] = []

    existing["sessions"].append(record)
    path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return path

def summarize_run(run_sessions: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute score progression and strongest/weakest criteria for the current run."""
    if not run_sessions:
        return {"rounds": 0}

    totals = [int(s.get("total_score", 0)) for s in run_sessions]
    metric_avgs: dict[str, float] = {}
    for m in METRICS:
        vals = [
            float(s["scores"][m])
            for s in run_sessions
            if isinstance(s.get("scores"), dict) and isinstance(s["scores"].get(m), (int, float))
        ]
        metric_avgs[m] = round(sum(vals) / len(vals), 1) if vals else 0.0

    strongest = max(metric_avgs, key=lambda k: metric_avgs[k])
    weakest = min(metric_avgs, key=lambda k: metric_avgs[k])

    return {
        "rounds": len(run_sessions),
        "totals": totals,
        "metric_averages": metric_avgs,
        "strongest": strongest,
        "weakest": weakest,
    }
