from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# --- Paths & Config ---
REPO_ROOT = Path(__file__).resolve().parent.parent
DATASETS_DIR = REPO_ROOT / "datasets"
TEXTS_DIR = DATASETS_DIR / "texts"
HISTORY_DIR = DATASETS_DIR / "history"

DEFAULT_TEXT_ID = os.getenv("TEXT_ID", "gatsby")
DEFAULT_CHUNKS = int(os.getenv("CHUNKS", "3"))
DEFAULT_CHUNK_OFFSET = int(os.getenv("CHUNK_OFFSET", "0"))
DEFAULT_MIN_WORDS = int(os.getenv("MIN_WORDS", "95"))
DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


@dataclass(frozen=True)
class OrchestratorConfig:
    text_id: str = DEFAULT_TEXT_ID
    chunks: int = DEFAULT_CHUNKS
    chunk_offset: int = DEFAULT_CHUNK_OFFSET
    min_words: int = DEFAULT_MIN_WORDS
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = DEFAULT_GEMINI_MODEL
    timeout_seconds: float = 30.0
    max_retries: int = 2


def load_text(text_id: str, texts_dir: Path = TEXTS_DIR) -> str:
    """Load a source passage from datasets/texts/<text_id>.txt."""
    text_file = texts_dir / f"{text_id}.txt"
    if not text_file.exists():
        raise FileNotFoundError(f"Text file not found: {text_file}")
    return text_file.read_text(encoding="utf-8")


def chunk_text(full_text: str, num_chunks: int, offset: int = 0) -> list[str]:
    """Split text into sentence-based chunks."""
    if num_chunks <= 0:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", full_text.strip()) if s.strip()]
    if not sentences:
        return []

    chunk_size = max(1, len(sentences) // num_chunks)
    chunks: list[str] = []
    for i in range(num_chunks):
        start = i * chunk_size + offset
        end = start + chunk_size
        if start < len(sentences):
            chunks.append(" ".join(sentences[start:end]))
    return chunks


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract a JSON object from plain text or markdown code fences."""
    cleaned = raw_text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fenced:
        cleaned = fenced.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]

    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def get_gemini_score(
    user_drabble: str,
    source_passage: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
    timeout_seconds: float = 30.0,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Score a drabble against a source passage using Gemini.

    Kept compatible with eval-harness/run_eval.py:
        from orchestrator.main import get_gemini_score
    """
    resolved_key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    resolved_model = (model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)).strip()

    if not resolved_key:
        return {"error": "GEMINI_API_KEY is not set"}

    prompt = (
        "You are an honest, fact-based literary coach. Score this 100-word drabble "
        "against the source passage it was inspired by.\n\n"
        f"SOURCE PASSAGE:\n{source_passage}\n\n"
        f"USER DRABBLE:\n{user_drabble}\n\n"
        "Score on three metrics (0-100 each):\n"
        "1. style_alignment: Sentence rhythm, vocabulary, and cadence match\n"
        "2. motif_recall: Retention of environmental details, objects, or themes\n"
        "3. creative_transposition: Intentional, imaginative variation from imitation\n\n"
        "Return ONLY a JSON object with keys: style_alignment, motif_recall, "
        "creative_transposition, and feedback."
    )

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{resolved_model}:generateContent?key={resolved_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    body = json.dumps(payload).encode("utf-8")

    last_error = "Unknown error"
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            candidates = data.get("candidates") or []
            parts = (
                candidates[0]
                .get("content", {})
                .get("parts", [])
                if candidates
                else []
            )
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
            parsed = _extract_json_object(text)
            if parsed is not None:
                return parsed
            last_error = f"Could not parse Gemini JSON response: {text[:200]}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = str(exc)

        if attempt < max_retries:
            time.sleep(0.5 * (2**attempt))

    return {"error": last_error}


def save_score(
    text_id: str,
    session_id: str,
    scores: dict[str, Any],
    history_dir: Path = HISTORY_DIR,
) -> Path:
    """Append evaluation scores to datasets/history/<text_id>_history.json."""
    history_dir.mkdir(parents=True, exist_ok=True)
    history_file = history_dir / f"{text_id}_history.json"

    if history_file.exists():
        history = json.loads(history_file.read_text(encoding="utf-8"))
        if not isinstance(history, dict) or not isinstance(history.get("sessions"), list):
            history = {"sessions": []}
    else:
        history = {"sessions": []}

    history["sessions"].append(
        {
            "session_id": session_id,
            "text_id": text_id,
            "scores": scores,
            "timestamp": time.time(),
        }
    )

    history_file.write_text(json.dumps(history, indent=2), encoding="utf-8")
    return history_file


def run_loop(config: OrchestratorConfig | None = None) -> int:
    """Main interactive orchestrator loop: Read -> Write -> Judge."""
    cfg = config or OrchestratorConfig()
    if not cfg.gemini_api_key:
        sys.stderr.write("Error: Set GEMINI_API_KEY environment variable\n")
        return 1

    print("=" * 60)
    print("  lit-flow-flash — Orchestrator (Python)")
    print("=" * 60)

    print(f"\nLoading text: {cfg.text_id}")
    full_text = load_text(cfg.text_id)
    chunks = chunk_text(full_text, cfg.chunks, cfg.chunk_offset)
    if not chunks:
        sys.stderr.write("Error: No chunks produced from source text\n")
        return 1

    for i, chunk in enumerate(chunks):
        preview = chunk[:500] + "..." if len(chunk) > 500 else chunk
        print(f"\n--- Chunk {i + 1}/{len(chunks)} ---\n{preview}")

    input("\nPress Enter when you're ready to write...")

    print("\nWrite your ~100-word drabble from memory.")
    drabble = input("\nYour drabble:\n> ").strip()

    word_count = len(drabble.split())
    if word_count < cfg.min_words:
        print(f"Warning: {word_count} words (minimum: {cfg.min_words}).")

    print("\nScoring drabble against source passage...")
    scores = get_gemini_score(
        drabble,
        chunks[0],
        api_key=cfg.gemini_api_key,
        model=cfg.gemini_model,
        timeout_seconds=cfg.timeout_seconds,
        max_retries=cfg.max_retries,
    )

    print("\n" + "=" * 60)
    print("  EVALUATION RESULTS")
    print("=" * 60)
    if "error" in scores:
        print(f"Error: {scores['error']}")
    else:
        print(f"  Style Alignment:        {scores.get('style_alignment', 'N/A')}/100")
        print(f"  Motif Recall:           {scores.get('motif_recall', 'N/A')}/100")
        print(f"  Creative Transposition: {scores.get('creative_transposition', 'N/A')}/100")
        print(f"\n  Feedback: {scores.get('feedback', 'N/A')}")

    session_id = f"session_{int(time.time())}"
    saved_path = save_score(cfg.text_id, session_id, scores)
    print(f"\nSession saved to {saved_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_loop())
