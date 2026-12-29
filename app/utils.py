# app/utils.py
"""Utility module — Python edition (zero external dependencies)"""
import hashlib
import json
from pathlib import Path
from typing import List, Optional


def hash_text(text: str) -> str:
    """Compute SHA-256 hash of text"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path) -> dict:
    """Load JSON from file"""
    with open(path) as f:
        return json.load(f)


def save_json(path: Path, data: dict):
    """Save data as JSON to file"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


def count_words(text: str) -> int:
    """Count words in text"""
    return len(text.split())


def similarity_ratio(a: str, b: str) -> float:
    """Simple character-level similarity ratio (0.0 to 1.0)"""
    if not a or not b:
        return 0.0
    # Use a simple approach: count common bigrams
    def bigrams(s: str) -> set:
        s = s.lower()
        return set(s[i:i+2] for i in range(len(s)-1))

    a_set = bigrams(a)
    b_set = bigrams(b)
    if not a_set or not b_set:
        return 0.0
    intersection = a_set & b_set
    union = a_set | b_set
    return len(intersection) / len(union)


def truncate(text: str, max_length: int = 500) -> str:
    """Truncate text to max_length with ellipsis"""
    if len(text) <= max_length:
        return text
    return text[:max_length-3] + "..."
