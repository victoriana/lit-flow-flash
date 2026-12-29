from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.parse r
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from orchestrator.trends import METRICS, append_session, summarize_run  # noqa: E402
from warm import CANON, ensure_book_cached  # noqa: E402

EXIT_COMMANDS = {"exit", "quit", ":q"}
MIN_EPIGRAM_WORDS = 15
MAX_EPIGRAM_WORDS = 25
MAX_EXCERPT_WORDS = 100

MODEL_CASCADE = [
    os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
    "gemini-2.5-flash",
    "gemini-3.5-flash-lite",
]
MODELS = list(dict.fromkeys(m.strip() for m in MODEL_CASCADE if m and m.strip()))


def is_exit(text: str) -> bool:
    return text.strip().lower() in EXIT_COMMANDS


def split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    raw_sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“‘'])", cleaned)
    return [s.strip() for s in raw_sentences if len(s.split()) >= 4]


def sample_excerpt(sentences: list[str], max_words: int = MAX_EXCERPT_WORDS) -> tuple[str, str, str]:
    """Slice a random sentence-bounded passage up to max_words."""
    if not sentences:
        return "", "", ""

    for _ in range(50):
        start_idx = random.randint(0, len(sentences) - 1)
        chosen: list[str] = []
        word_total = 0
        for s in sentences[start_idx:]:
            w = len(s.split())
            if word_total + w <= max_words:
                chosen.append(s)
                word_total += w
            else:
                break
        if len(chosen) >= 1 and word_total >= 40:
            return " ".join(chosen), chosen[0], chosen[-1]

    first = " ".join(sentences[0].split()[:max_words])
    return first, first, first


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        s, e = text.find("{"), text.rfind("}")
        if s != -1 and e > s:
            text = text[s : e + 1]
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def call_gemini_json(prompt: str, api_key: str) -> dict[str, Any]:
    timeout_s = max(1.0, float(os.getenv("LLM_TIMEOUT_MS", "25000")) / 1000.0)
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
    ).encode("utf-8")

    for model in MODELS:
        # url = f"https://googleapis.com{model}:generateContent?key={api_key}"
        url = urllib.parse.urlunparse(
            (
                "https",
                ".".join(["generativelanguage", "googleapis", "com"]),
                f"/v1beta/models/{model}:generateContent",
                "",
                f"key={api_key}",
                "",
            )
        )
        for attempt in range(1, 3):
            print(f"[LLM] Calling {model} (attempt {attempt}/2, timeout {timeout_s:.0f}s)...")
            t0 = time.time()
            req = urllib.request.Request(
                url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    elapsed = time.time() - t0
                    body = json.loads(resp.read().decode("utf-8"))
                parts = body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                parsed = _extract_json(text)
                if parsed is not None:
                    print(f"[LLM] {model} responded in {elapsed:.1f}s.")
                    return parsed
                print(f"[LLM] {model} returned unparseable JSON after {elapsed:.1f}s.")
                break
            except urllib.error.HTTPError as exc:
                elapsed = time.time() - t0
                err_body = exc.read().decode("utf-8", errors="replace")
                print(f"[LLM] {model} failed after {elapsed:.1f}s (status={exc.code}): {err_body[:240]}")
                if exc.code == 503 and attempt < 2:
                    print(f"[503 Busy] Retrying {model} in 1s...")
                    time.sleep(1.0)
                    continue
                break
            except Exception as exc:
                elapsed = time.time() - t0
                print(f"[LLM] {model} failed after {elapsed:.1f}s (status=unknown): {exc}")
                break

    raise RuntimeError("All Gemini models in fallback cascade failed.")


def evaluate_epigram(epigram: str, excerpt: str, book: dict[str, Any], api_key: str) -> dict[str, Any]:
    prompt = (
        f"You are an honest, fact-based literary coach evaluating a 15-25 word EPIGRAM "
        f"inspired by an excerpt from '{book['title']}' by {book['author']}.\n\n"
        f"SOURCE EXCERPT:\n{excerpt}\n\n"
        f"STUDENT EPIGRAM:\n{epigram}\n\n"
        "Score each of the 5 metrics from 0 to 10 (integers):\n"
        "1. style_alignment: Voice and cadence echo of the source author\n"
        "2. motif_reuse: Subtle reinterpretation of symbols, images, or tensions from the excerpt\n"
        "3. precision: Exactness of word choice and phrasing\n"
        "4. concision: Zero wasted filler; sage insight allowed, edict-like commands (never/always/must) penalized\n"
        "5. originality: Fresh transformation (penalize verbatim copying from the excerpt)\n\n"
        "Return ONLY a JSON object with integer keys: style_alignment, motif_reuse, precision, "
        "concision, originality, and a concise 2-3 sentence string key: feedback."
    )
    raw = call_gemini_json(prompt, api_key)
    scores: dict[str, int] = {}
    for m in METRICS:
        val = raw.get(m, 0)
        try:
            scores[m] = max(0, min(10, int(round(float(val)))))
        except (TypeError, ValueError):
            scores[m] = 0
    return {
        "scores": scores,
        "total_score": sum(scores.values()),
        "feedback": str(raw.get("feedback", "No feedback provided.")).strip(),
    }


def generate_closing_comment(run_sessions: list[dict[str, Any]], api_key: str) -> str:
    stats = summarize_run(run_sessions)
    if stats.get("rounds", 0) == 0:
        return ""
    prompt = (
        "You are a concise literary coach summarizing a student's epigram practice run.\n"
        f"Stats: {json.dumps(stats)}\n"
        "Write a single 2-sentence closing trend comment mentioning score progression across rounds, "
        "strongest and weakest criteria with averages, and one concrete focus for the next round. "
        'Return ONLY JSON: {"comment": "..."}'
    )
    try:
        res = call_gemini_json(prompt, api_key)
        return str(res.get("comment", "")).strip()
    except Exception:
        return (
            f"Across {stats['rounds']} round(s), your scores were {stats['totals']}. "
            f"Strongest: {stats['strongest']}; focus next on {stats['weakest']}."
        )


def choose_book() -> dict[str, Any] | None:
    print("\nChoose a book:")
    for idx, b in enumerate(CANON, start=1):
        print(f'  {idx}) "{b["title"]}" ({b["year"]}) — {b["author"]}')

    while True:
        choice = input('\nSelect [1-2] or title (or type "exit"): ').strip()
        if is_exit(choice):
            return None
        if choice in {"1", "2"}:
            return CANON[int(choice) - 1]
        for b in CANON:
            if choice.lower() in b["title"].lower() or choice.lower() in b["author"].lower():
                return b
        print('Invalid selection. Enter 1, 2, a title, or "exit".')


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        sys.stderr.write("Error: Set GEMINI_API_KEY environment variable.\n")
        return 1

    user_id = os.getenv("USER_ID", "default").strip() or "default"
    book_sentences: dict[str, list[str]] = {}
    run_sessions: list[dict[str, Any]] = []
    round_num = 1

    while True:
        print("\n==========================================")
        print(f"      L I T - F L O W - F L A S H  (R{round_num})")
        print('      (Type "exit" at any prompt to quit)')
        print("==========================================")

        book = choose_book()
        if book is None:
            break

        if book["key"] not in book_sentences:
            path = ensure_book_cached(book)
            book_sentences[book["key"]] = split_sentences(path.read_text(encoding="utf-8"))

        sentences = book_sentences[book["key"]]
        aborted = False

        while True:
            excerpt, start_sent, end_sent = sample_excerpt(sentences, MAX_EXCERPT_WORDS)
            word_len = len(excerpt.split())
            print(f"\n--- EXCERPT ({word_len} / {MAX_EXCERPT_WORDS} words max) ---")
            print(excerpt)
            print("-" * 50)
            action = input('Press [Enter] to write your epigram, "r" to reroll, or "exit": ').strip()
            if is_exit(action):
                aborted = True
                break
            if action.lower() in {"r", "reroll"}:
                continue
            break

        if aborted:
            break

        print(f"\nForm: Epigram — {MIN_EPIGRAM_WORDS}–{MAX_EPIGRAM_WORDS} words (single focused flash insight; sage allowed, avoid edicts)")
        epigram = ""
        while True:
            draft = input(f'\nDraft your epigram ({MIN_EPIGRAM_WORDS}–{MAX_EPIGRAM_WORDS} words, or type "exit"):\n> ').strip()
            if is_exit(draft):
                aborted = True
                break
            wc = len(draft.split())
            if wc < MIN_EPIGRAM_WORDS or wc > MAX_EPIGRAM_WORDS:
                print(f"Word count error: Must be {MIN_EPIGRAM_WORDS}–{MAX_EPIGRAM_WORDS} words (you wrote {wc}). Try again.")
                continue
            epigram = draft
            break

        if aborted:
            break

        print("\nEvaluating epigram...")
        try:
            eval_res = evaluate_epigram(epigram, excerpt, book, api_key)
        except Exception as exc:
            print(f"Evaluation failed: {exc}")
            continue

        scores = eval_res["scores"]
        total = eval_res["total_score"]
        feedback = eval_res["feedback"]

        print("\n==========================================")
        print(f" SCORE: {total} / 50")
        print("==========================================")
        print(f"Style Alignment: {scores['style_alignment']}/10")
        print(f"Motif Reuse:     {scores['motif_reuse']}/10")
        print(f"Precision:       {scores['precision']}/10")
        print(f"Concision:       {scores['concision']}/10")
        print(f"Originality:     {scores['originality']}/10")
        print(f"\nFEEDBACK:\n{feedback}")
        print("==========================================")

        session_record = {
            "form": "epigram",
            "sourceMode": "verbatim-canon-random",
            "book": book["title"],
            "author": book["author"],
            "gutenbergId": book["pg_id"],
            "startSentence": start_sent,
            "endSentence": end_sent,
            "excerpt": excerpt,
            "submission": epigram,
            "wordCount": len(epigram.split()),
            "scores": scores,
            "total_score": total,
            "feedback": feedback,
            "timestamp": time.time(),
        }
        state_path = append_session(session_record, user_id=user_id)
        run_sessions.append(session_record)
        print(f"\nSession saved to {state_path}")

        cont = input('\nPress [Enter] for another round, or type "exit": ').strip()
        if is_exit(cont):
            break
        round_num += 1

    print("\nExiting cleanly...")
    if run_sessions:
        comment = generate_closing_comment(run_sessions, api_key)
        print("\n==========================================")
        print(f" CLOSING TREND COMMENT (THIS RUN: {len(run_sessions)} ROUNDS)")
        print("==========================================")
        print(comment)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
