# orchestrator/main.py
import os
import sys
import json
import time
import subprocess
from pathlib import Path
from typing import Optional

# --- Configuration ---
TEXT_ID = os.getenv("TEXT_ID", "gatsby")
CHUNKS = int(os.getenv("CHUNKS", "3"))
CHUNK_OFFSET = int(os.getenv("CHUNK_OFFSET", "0"))
MIN_WORDS = int(os.getenv("MIN_WORDS", "95"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

DATASETS_DIR = Path(__file__).parent.parent / "datasets"
TEXTS_DIR = DATASETS_DIR / "texts"
HISTORY_DIR = DATASETS_DIR / "history"
ORCHESTRATOR_DIR = Path(__file__).parent

def load_text(text_id: str) -> str:
    """Load a text file from datasets/texts/"""
    text_file = TEXTS_DIR / f"{text_id}.txt"
    if not text_file.exists():
        raise FileNotFoundError(f"Text file not found: {text_file}")
    with open(text_file) as f:
        return f.read()

def chunk_text(full_text: str, num_chunks: int, offset: int = 0) -> list:
    """Split text into chunks by sentences"""
    sentences = [s.strip() for s in full_text.replace("\n", " ").split(".") if s.strip()]
    chunk_size = max(1, len(sentences) // num_chunks)
    chunks = []
    for i in range(num_chunks):
        start = i * chunk_size + offset
        end = start + chunk_size
        if start < len(sentences):
            chunk = ". ".join(sentences[start:end]) + "."
            chunks.append(chunk)
    return chunks

def get_gemini_score(user_drabble: str, source_passage: str) -> dict:
    """Score the drabble against the source passage using Gemini"""
    prompt = f"""You are an honest, fact-based literary coach. Score this 100-word drabble against the source passage it was inspired by.

SOURCE PASSAGE:
{source_passage}

USER DRABBLE:
{user_drabble}

Score on three metrics (0-100 each):
1. style_alignment: How closely the drabble matches the source's sentence rhythm, vocabulary, and cadence
2. motif_recall: How many environmental details, objects, or thematic elements from the source were retained
3. creative_transposition: How effectively the drabble pivoted from imitation into intentional, imaginative variation

Return ONLY a JSON object with keys: style_alignment, motif_recall, creative_transposition, and a brief feedback string."""

    import urllib.request

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"

    payload = {
        "contents": [{
            "parts": [{"text": prompt}]
        }]
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})

    try:
        with urllib.request.urlopen(req) as response:
            result = json.loads(response.read().decode())
            text = result["candidates"][0]["content"]["parts"][0]["text"]
            # Parse the JSON from Gemini's response
            for line in text.split("\n"):
                if line.strip().startswith("{"):
                    score = json.loads(line)
                    return score
            return {"error": "Could not parse Gemini response"}
    except Exception as e:
        return {"error": str(e)}

def save_score(text_id: str, session_id: str, scores: dict):
    """Save evaluation scores to local JSON state"""
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    history_file = HISTORY_DIR / f"{text_id}_history.json"

    if history_file.exists():
        with open(history_file) as f:
            history = json.load(f)
    else:
        history = {"sessions": []}

    history["sessions"].append({
        "session_id": session_id,
        "text_id": text_id,
        "scores": scores,
        "timestamp": time.time()
    })

    with open(history_file, "w") as f:
        json.dump(history, f, indent=2)

def run_loop():
    """Main orchestrator loop: Read → Write → Judge"""
    print("=" * 60)
    print("  lit-flow-flash — Python Edition")
    print("=" * 60)

    # --- Phase 1: Read ---
    print(f"\n📖 Loading text: {TEXT_ID}")
    full_text = load_text(TEXT_ID)
    chunks = chunk_text(full_text, CHUNKS, CHUNK_OFFSET)

    for i, chunk in enumerate(chunks):
        print(f"\n--- Chunk {i+1}/{len(chunks)} ---")
        print(chunk[:500] + "..." if len(chunk) > 500 else chunk)

    print("\nTake 30 minutes to read and absorb the passage.")
    input("\nPress Enter when you're ready to write...")

    # --- Phase 2: Write ---
    print("\nNow write your 100-word drabble from memory.")
    print("   (No AI, no tools — just you and your memory.)")
    drabble = input("\nYour drabble:\n> ")

    word_count = len(drabble.split())
    if word_count < MIN_WORDS:
        print(f"Warning: Your drabble is {word_count} words (minimum: {MIN_WORDS}).")

    # --- Phase 3: Judge ---
    print("\nScoring your drabble against the source passage...")
    source_passage = " ".join(chunks[:1])  # Score against first chunk
    scores = get_gemini_score(drabble, source_passage)

    print("\n" + "=" * 60)
    print("  EVALUATION RESULTS")
    print("=" * 60)
    if "error" in scores:
        print(f"Error: {scores['error']}")
    else:
        print(f"  Style Alignment:   {scores.get('style_alignment', 'N/A')}/100")
        print(f"  Motif Recall:      {scores.get('motif_recall', 'N/A')}/100")
        print(f"  Creative Transposition: {scores.get('creative_transposition', 'N/A')}/100")
        print(f"\n  Feedback: {scores.get('feedback', 'N/A')}")

    # Save to local state
    session_id = f"session_{int(time.time())}"
    save_score(TEXT_ID, session_id, scores)
    print(f"\nSession saved to {HISTORY_DIR}")
    print("  Your clarity trends will accumulate over time.")

if __name__ == "__main__":
    if not GEMINI_API_KEY:
        print("Error: Set GEMINI_API_KEY environment variable")
        sys.exit(1)
    run_loop()
