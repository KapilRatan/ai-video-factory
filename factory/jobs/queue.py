"""Job orchestration.

Design goals (from ARCHITECTURE.md section 2, `jobs`):
- Every pipeline stage (script-gen, brief-gen, asset-gen, anim-plan,
  anim-render, tts, align, compose, qa, export) is one Job.
- Jobs form a DAG via `depends_on`. A job only becomes runnable once all
  its dependencies are COMPLETED.
- Idempotent + checkpointed: job state lives in SQLite, so a Colab
  disconnect/restart just calls `run_pending()` again and resumes instead
  of re-running completed work.
- Same interface locally (this SQLite queue) and in production
  (swap for Celery+Redis) — callers only see `enqueue`, `run_pending`,
  `get_status`.

This is intentionally a simple polling executor, not a distributed worker
pool — correct for single-notebook Colab use. Scaling out later means
replacing JobQueue's internals, not its call sites.
"""

from __future__ import annotations

import json
import sqlite3
import time
import traceback
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterator, Optional

from factory.core.config import settings
from factory.core.events import bus

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id       TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL,
    job_type     TEXT NOT NULL,
    args_json    TEXT NOT NULL,
    depends_on_json TEXT NOT NULL DEFAULT '[]',
    status       TEXT NOT NULL DEFAULT 'pending',
    attempts     INTEGER NOT NULL DEFAULT 0,
    max_retries  INTEGER NOT NULL DEFAULT 3,
    error        TEXT,
    result_json  TEXT,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (project_id, status);
"""


class JobStatus(str, Enum):
    PENDING = "pending"
    BLOCKED = "blocked"      # dependencies not yet complete
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


JobHandler = Callable[[dict[str, Any]], dict[str, Any]]


class JobQueue:
    def __init__(self, db_path: str | None = None) -> None:
        settings.ensure_dirs()
        self.db_path = db_path or settings.db_path
        self._handlers: dict[str, JobHandler] = {}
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

    def register(self, job_type: str, handler: JobHandler) -> None:
        """Register the function that executes a given job_type. Handlers
        take the job's `args` dict and return a result dict that gets
        stored and passed to dependents via `get_result`."""
        self._handlers[job_type] = handler

    def enqueue(self, project_id: str, job_id: str, job_type: str,
                args: dict[str, Any], depends_on: list[str] | None = None,
                max_retries: int | None = None) -> str:
        """Idempotent: re-enqueuing the same job_id is a no-op if it already
        exists (this is what makes resumption safe to call blindly)."""
        depends_on = depends_on or []
        with self._conn() as conn:
            existing = conn.execute("SELECT job_id FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if existing:
                return job_id
            conn.execute(
                "INSERT INTO jobs (job_id, project_id, job_type, args_json, depends_on_json, "
                "status, max_retries, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (job_id, project_id, job_type, json.dumps(args), json.dumps(depends_on),
                 JobStatus.PENDING.value, max_retries or settings.job_max_retries, time.time(), time.time()),
            )
        return job_id

    def get_status(self, job_id: str) -> Optional[str]:
        with self._conn() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            return row["status"] if row else None

    def get_result(self, job_id: str) -> Optional[dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT result_json FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None or row["result_json"] is None:
                return None
            return json.loads(row["result_json"])

    def _dependencies_met(self, conn: sqlite3.Connection, depends_on: list[str]) -> bool:
        if not depends_on:
            return True
        placeholders = ",".join("?" for _ in depends_on)
        rows = conn.execute(
            f"SELECT job_id, status FROM jobs WHERE job_id IN ({placeholders})", depends_on
        ).fetchall()
        statuses = {r["job_id"]: r["status"] for r in rows}
        return all(statuses.get(d) == JobStatus.COMPLETED.value for d in depends_on)

    def run_pending(self, project_id: str | None = None, limit: int = 100) -> dict[str, int]:
        """Run all currently-runnable jobs once (single pass — call this in
        a loop, e.g. from a Colab cell, until no PENDING/BLOCKED jobs remain
        or all remaining are FAILED). Returns counts by outcome."""
        counts = {"ran": 0, "completed": 0, "failed": 0, "still_blocked": 0}
        with self._conn() as conn:
            q = "SELECT * FROM jobs WHERE status IN (?, ?)"
            params: list[Any] = [JobStatus.PENDING.value, JobStatus.BLOCKED.value]
            if project_id:
                q += " AND project_id=?"
                params.append(project_id)
            q += " LIMIT ?"
            params.append(limit)
            rows = conn.execute(q, params).fetchall()

        for row in rows:
            depends_on = json.loads(row["depends_on_json"])
            with self._conn() as conn:
                ready = self._dependencies_met(conn, depends_on)
            if not ready:
                self._set_status(row["job_id"], JobStatus.BLOCKED)
                counts["still_blocked"] += 1
                continue

            handler = self._handlers.get(row["job_type"])
            if handler is None:
                raise RuntimeError(f"No handler registered for job_type={row['job_type']!r}")

            self._set_status(row["job_id"], JobStatus.RUNNING)
            bus.emit("job.started", {"job_id": row["job_id"], "job_type": row["job_type"]})
            args = json.loads(row["args_json"])
            counts["ran"] += 1
            try:
                result = handler(args)
                self._complete(row["job_id"], result)
                counts["completed"] += 1
                bus.emit("job.completed", {"job_id": row["job_id"], "job_type": row["job_type"]})
            except Exception as exc:  # noqa: BLE001 — must not crash the whole run
                self._fail(row["job_id"], row["attempts"], row["max_retries"], exc)
                counts["failed"] += 1
                bus.emit("job.failed", {"job_id": row["job_id"], "job_type": row["job_type"], "error": str(exc)})

        return counts

    def run_until_done(self, project_id: str, max_passes: int = 50) -> dict[str, int]:
        """Convenience loop for scripts/Colab cells: repeatedly calls
        run_pending until nothing progresses or max_passes is hit."""
        totals = {"ran": 0, "completed": 0, "failed": 0, "still_blocked": 0}
        for _ in range(max_passes):
            counts = self.run_pending(project_id=project_id)
            for k in totals:
                totals[k] += counts[k]
            if counts["ran"] == 0:
                break
        return totals

    def _set_status(self, job_id: str, status: JobStatus) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET status=?, updated_at=? WHERE job_id=?",
                (status.value, time.time(), job_id),
            )

    def _complete(self, job_id: str, result: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET status=?, result_json=?, updated_at=? WHERE job_id=?",
                (JobStatus.COMPLETED.value, json.dumps(result), time.time(), job_id),
            )

    def _fail(self, job_id: str, attempts: int, max_retries: int, exc: Exception) -> None:
        attempts += 1
        status = JobStatus.PENDING if attempts <= max_retries else JobStatus.FAILED
        with self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET status=?, attempts=?, error=?, updated_at=? WHERE job_id=?",
                (status.value, attempts, f"{exc}\n{traceback.format_exc()}", time.time(), job_id),
            )


queue = JobQueue()
