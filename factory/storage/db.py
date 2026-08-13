"""Storage layer.

Two responsibilities, kept in one module for the skeleton (split into
storage/db.py + storage/cache.py later if it grows):

1. Project store — durable key/value-ish state for every contract object,
   keyed by (project_id, entity_type, entity_id) with a version column so
   regeneration history isn't destructive.
2. Generation cache — content-addressed cache for AI-provider calls, keyed
   by a caller-supplied cache key (provider + prompt hash + character_id +
   seed), so identical regenerate calls don't re-spend API budget.

SQLite is deliberately chosen over Postgres for the skeleton: it requires
zero setup in Colab/local dev and the interface below is the only thing
other modules touch, so swapping the backend later doesn't ripple outward.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from pydantic import BaseModel

from factory.core.config import settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    project_id   TEXT NOT NULL,
    entity_type  TEXT NOT NULL,
    entity_id    TEXT NOT NULL,
    version      INTEGER NOT NULL,
    locked       INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    updated_at   REAL NOT NULL,
    PRIMARY KEY (project_id, entity_type, entity_id, version)
);

CREATE INDEX IF NOT EXISTS idx_entities_latest
    ON entities (project_id, entity_type, entity_id, version DESC);

CREATE TABLE IF NOT EXISTS gen_cache (
    cache_key    TEXT PRIMARY KEY,
    file_ref     TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at   REAL NOT NULL
);
"""


class Storage:
    def __init__(self, db_path: str | None = None) -> None:
        settings.ensure_dirs()
        self.db_path = db_path or settings.db_path
        with self._conn() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # -- entity store --------------------------------------------------

    def save(self, project_id: str, entity_type: str, entity_id: str,
              obj: BaseModel, locked: bool = False) -> int:
        """Save a new version of an entity. Returns the new version number.
        Never overwrites a prior version — regeneration history is preserved
        so a bad regen can be inspected/rolled back."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT MAX(version) as v FROM entities WHERE project_id=? AND entity_type=? AND entity_id=?",
                (project_id, entity_type, entity_id),
            ).fetchone()
            next_version = (row["v"] or 0) + 1
            conn.execute(
                "INSERT INTO entities (project_id, entity_type, entity_id, version, locked, payload_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project_id, entity_type, entity_id, next_version, int(locked),
                 obj.model_dump_json(), time.time()),
            )
            return next_version

    def load_latest(self, project_id: str, entity_type: str, entity_id: str) -> Optional[dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json, version, locked FROM entities "
                "WHERE project_id=? AND entity_type=? AND entity_id=? "
                "ORDER BY version DESC LIMIT 1",
                (project_id, entity_type, entity_id),
            ).fetchone()
            if row is None:
                return None
            data = json.loads(row["payload_json"])
            data["_version"] = row["version"]
            data["_locked"] = bool(row["locked"])
            return data

    def list_latest_by_type(self, project_id: str, entity_type: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT e.payload_json, e.version, e.locked FROM entities e
                INNER JOIN (
                    SELECT entity_id, MAX(version) as maxv FROM entities
                    WHERE project_id=? AND entity_type=?
                    GROUP BY entity_id
                ) latest ON e.entity_id = latest.entity_id AND e.version = latest.maxv
                WHERE e.project_id=? AND e.entity_type=?
                """,
                (project_id, entity_type, project_id, entity_type),
            ).fetchall()
            out = []
            for row in rows:
                data = json.loads(row["payload_json"])
                data["_version"] = row["version"]
                data["_locked"] = bool(row["locked"])
                out.append(data)
            return out

    def set_locked(self, project_id: str, entity_type: str, entity_id: str, locked: bool) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE entities SET locked=? WHERE project_id=? AND entity_type=? AND entity_id=? "
                "AND version = (SELECT MAX(version) FROM entities WHERE project_id=? AND entity_type=? AND entity_id=?)",
                (int(locked), project_id, entity_type, entity_id, project_id, entity_type, entity_id),
            )

    # -- generation cache -------------------------------------------------

    def cache_get(self, cache_key: str) -> Optional[dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT file_ref, metadata_json FROM gen_cache WHERE cache_key=?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            return {"file_ref": row["file_ref"], "metadata": json.loads(row["metadata_json"])}

    def cache_put(self, cache_key: str, file_ref: str, metadata: dict[str, Any] | None = None) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO gen_cache (cache_key, file_ref, metadata_json, created_at) VALUES (?, ?, ?, ?)",
                (cache_key, file_ref, json.dumps(metadata or {}), time.time()),
            )


storage = Storage()
