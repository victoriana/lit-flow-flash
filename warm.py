#!/usr/bin/env python3
"""Pre-warm the Project Gutenberg canon corpus into CORPUS_DIR (.corpus/cache)."""
from __future__ import annotations

import os
import re
import urllib.request
from pathlib import Path

CANON = [
    {
        "key": "udolpho",
        "title": "The Mysteries of Udolpho",
        "author": "Ann Radcliffe",
        "year": 1794,
        "pg_id": 3268,
        "local_fallback": Path("datasets/texts/radcliffe.txt"),
    },
    {
        "key": "gatsby",
        "title": "The Great Gatsby",
        "author": "F. Scott Fitzgerald",
        "year": 1925,
        "pg_id": 64317,
        "local_fallback": Path("datasets/texts/gatsby.txt"),
    },
]

def get_cache_dir() -> Path:
    corpus_dir = Path(os.getenv("CORPUS_DIR", ".corpus"))
    cache_dir = corpus_dir / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir

def strip_gutenberg_boilerplate(raw_text: str) -> str:
    """Remove Project Gutenberg header and footer markers."""
    text = raw_text.replace("\r\n", "\n")
    start_match = re.search(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", text, re.IGNORECASE)
    if start_match:
        text = text[start_match.end():]
    end_match = re.search(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", text, re.IGNORECASE)
    if end_match:
        text = text[:end_match.start()]
    return text.strip()

def fetch_gutenberg_text(pg_id: int, mirror: str) -> str:
    urls = [
        f"{mirror}/cache/epub/{pg_id}/pg{pg_id}.txt",
        f"{mirror}/files/{pg_id}/{pg_id}-0.txt",
        f"{mirror}/files/{pg_id}/{pg_id}.txt",
    ]
    last_err: Exception | None = None
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "lit-flow-flash/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Failed to download PG #{pg_id}: {last_err}")

def ensure_book_cached(book: dict, force: bool = False) -> Path:
    cache_dir = get_cache_dir()
    out_file = cache_dir / f"{book['pg_id']}.txt"
    if out_file.exists() and not force and out_file.stat().st_size > 1000:
        return out_file

    mirror = os.getenv("PG_MIRROR", "https://gutenberg.org").rstrip("/")
    try:
        print(f"Downloading '{book['title']}' (PG #{book['pg_id']}) from {mirror}...")
        raw = fetch_gutenberg_text(book["pg_id"], mirror)
        cleaned = strip_gutenberg_boilerplate(raw)
    except Exception as exc:
        fallback = Path(__file__).resolve().parent / book["local_fallback"]
        if fallback.exists():
            print(f"  Download failed ({exc}); using local fallback {fallback}")
            cleaned = strip_gutenberg_boilerplate(fallback.read_text(encoding="utf-8", errors="replace"))
        else:
            raise

    out_file.write_text(cleaned, encoding="utf-8")
    return out_file

def warm_all(force: bool = False) -> None:
    print("Pre-warming lit-flow-flash corpus...")
    for book in CANON:
        path = ensure_book_cached(book, force=force)
        words = len(path.read_text(encoding="utf-8").split())
        print(f"  [OK] {book['title']} ({book['author']}) -> {path} ({words:,} words)")
    print("Corpus ready.")

if __name__ == "__main__":
    warm_all()
