"""Histórico de processamentos em SQLite."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from . import config


@contextmanager
def _db():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DATA_DIR / "jobs.db", timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, url TEXT, created REAL, status TEXT, stage TEXT,
                options TEXT, result TEXT, error TEXT)"""
        )
        yield conn
        conn.commit()
    finally:
        conn.close()


def _row(r: sqlite3.Row, full: bool = True) -> dict:
    result = json.loads(r["result"]) if r["result"] else None
    job = {
        "id": r["id"],
        "url": r["url"],
        "created": r["created"],
        "status": r["status"],
        "stage": r["stage"],
        "options": json.loads(r["options"] or "{}"),
        "error": r["error"],
    }
    if full:
        job["result"] = result
    else:
        job["title"] = (result or {}).get("title")
    return job


def create(url: str, options: dict) -> dict:
    job_id = uuid.uuid4().hex[:12]
    with _db() as c:
        c.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)",
            (job_id, url, time.time(), "queued", "Na fila", json.dumps(options), None, None),
        )
    return get(job_id)


def update(job_id: str, **fields) -> None:
    if "result" in fields:
        fields["result"] = json.dumps(fields["result"], ensure_ascii=False)
    sets = ", ".join(f"{k}=?" for k in fields)
    with _db() as c:
        c.execute(f"UPDATE jobs SET {sets} WHERE id=?", (*fields.values(), job_id))


def get(job_id: str) -> dict | None:
    with _db() as c:
        r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return _row(r) if r else None


def recent(limit: int = 30) -> list[dict]:
    with _db() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r, full=False) for r in rows]


def delete(job_id: str) -> None:
    with _db() as c:
        c.execute("DELETE FROM jobs WHERE id=?", (job_id,))


def fail_unfinished() -> None:
    """Jobs que ficaram no meio quando o servidor reiniciou."""
    with _db() as c:
        c.execute(
            "UPDATE jobs SET status='error', error='O servidor reiniciou durante o processamento. Tente de novo.' "
            "WHERE status IN ('queued','running')"
        )
