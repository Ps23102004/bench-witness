"""Disk cache for API responses: same key never hits the API twice."""
import hashlib
import json
from pathlib import Path

CACHE_DIR = Path("cache")


def cache_key(**parts) -> str:
    """Stable key from JSON-serialisable parts (model, prompt, file sha256, metadata...)."""
    blob = json.dumps(parts, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cached(key: str, producer, cache_dir=CACHE_DIR) -> str:
    """Return the cached text for key, or call producer() once, store, and return it."""
    path = Path(cache_dir) / f"{key}.txt"
    if path.exists():
        return path.read_text()
    text = producer()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return text
