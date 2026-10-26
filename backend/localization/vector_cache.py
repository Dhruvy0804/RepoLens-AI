"""Content-addressed vector cache; no source text or executable serialization."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from config.settings import settings


# shortcut: cache entries accumulate, add eviction when storage becomes a constraint.
class VectorCache:
    def __init__(self, namespace):
        root = Path(settings.index_cache_dir)
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "embeddings.sqlite3"
        self.namespace = hashlib.sha256(namespace.encode()).hexdigest()
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS vectors (
                namespace TEXT, backend TEXT, content_hash TEXT, dimension INTEGER, vector BLOB,
                PRIMARY KEY(namespace, backend, content_hash))""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def key(text):
        return hashlib.sha256(text.encode()).hexdigest()

    def get(self, texts, backend):
        keys = {self.key(text) for text in texts}
        with self.connect() as db:
            rows = db.execute("SELECT content_hash, dimension, vector FROM vectors WHERE namespace=? AND backend=?",
                              (self.namespace, backend)).fetchall()
        values = {}
        for key, dimension, blob in rows:
            if key not in keys:
                continue
            vector = np.frombuffer(blob, dtype=np.float32).copy()
            if dimension > 0 and len(vector) == dimension and np.isfinite(vector).all():
                values[key] = vector
        return values

    def put(self, values, backend):
        with self.connect() as db:
            db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?, ?, ?, ?)",
                           [(self.namespace, backend, key, len(vector), vector.astype(np.float32).tobytes())
                            for key, vector in values.items()])


def model_namespace(model, use_ollama):
    fingerprint = settings.embedding_revision
    if use_ollama:
        import httpx
        # A mutable Ollama tag must not silently reuse vectors from older weights.
        response = httpx.get(settings.ollama_base_url.rstrip("/") + "/api/tags", timeout=5)
        response.raise_for_status()
        wanted = model if ":" in model else model + ":latest"
        fingerprint = next((m["digest"] for m in response.json().get("models", [])
                            if m.get("name") == wanted), fingerprint)
        if not fingerprint:
            raise ValueError("Embedding model digest is unavailable; cache reuse is disabled for this build.")
    return json.dumps({"model": model, "revision": fingerprint, "endpoint": settings.ollama_base_url,
                       "format": 1}, sort_keys=True)
