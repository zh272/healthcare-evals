"""On-disk response cache keyed on (benchmark, example_id, model, prompt_hash).

Lets you re-run grading/reporting without re-spending API calls. Wraps any Model.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from pathlib import Path

from .model import Model
from .types import ModelResponse


def prompt_hash(messages: list[dict], system: str | None, tools: list[dict] | None, **kw) -> str:
    payload = json.dumps(
        {
            "messages": messages,
            "system": system,
            "tools": tools,
            "kw": {k: v for k, v in sorted(kw.items()) if k != "example_id"},
        },
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


class ResponseCache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS responses ("
            "  key TEXT PRIMARY KEY, benchmark TEXT, example_id TEXT, model TEXT, payload TEXT)"
        )
        self._conn.commit()

    @staticmethod
    def _key(benchmark: str, example_id: str, model: str, phash: str) -> str:
        return f"{benchmark}|{example_id}|{model}|{phash}"

    def get(self, benchmark, example_id, model, phash) -> ModelResponse | None:
        key = self._key(benchmark, example_id, model, phash)
        with self._lock:
            row = self._conn.execute("SELECT payload FROM responses WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        d = json.loads(row[0])
        return ModelResponse(**d)

    def put(self, benchmark, example_id, model, phash, resp: ModelResponse) -> None:
        key = self._key(benchmark, example_id, model, phash)
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO responses VALUES (?,?,?,?,?)",
                (key, benchmark, example_id, model, json.dumps(resp.to_dict())),
            )
            self._conn.commit()

    def close(self) -> None:
        self._conn.close()


class CachedModel(Model):
    """Model decorator that reads/writes a ResponseCache. Errors are never cached."""

    def __init__(self, inner: Model, cache: ResponseCache, benchmark: str):
        self.inner = inner
        self.cache = cache
        self.benchmark = benchmark
        self.name = inner.name
        self.hits = 0
        self.misses = 0

    def generate(self, messages, system=None, tools=None, **kw) -> ModelResponse:
        example_id = kw.get("example_id", "_")
        phash = prompt_hash(messages, system, tools, **kw)
        hit = self.cache.get(self.benchmark, example_id, self.name, phash)
        if hit is not None:
            self.hits += 1
            return hit
        self.misses += 1
        resp = self.inner.generate(messages, system=system, tools=tools, **kw)
        if not resp.error:
            self.cache.put(self.benchmark, example_id, self.name, phash, resp)
        return resp
