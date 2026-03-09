"""
api/cache.py – SQLite-backed cache for Overpass API responses.
Each query is stored keyed by (province, category) with a TTL.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import CACHE_DB, CACHE_TTL_HOURS

logger = logging.getLogger(__name__)


def _ensure_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_cache (
            cache_key  TEXT PRIMARY KEY,
            payload    TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def _connect() -> sqlite3.Connection:
    CACHE_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(CACHE_DB))
    _ensure_db(conn)
    return conn


def get_cached(cache_key: str) -> list[dict] | None:
    """Return cached payload if it exists and is not expired, else None."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT payload, fetched_at FROM api_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if row is None:
            return None
        payload_json, fetched_at_str = row
        fetched_at = datetime.fromisoformat(fetched_at_str)
        expiry = fetched_at + timedelta(hours=CACHE_TTL_HOURS)
        if datetime.now(timezone.utc) > expiry:
            logger.debug("Cache expired for key: %s", cache_key)
            conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (cache_key,))
            conn.commit()
            return None
        logger.debug("Cache hit for key: %s", cache_key)
        return json.loads(payload_json)
    finally:
        conn.close()


def set_cached(cache_key: str, data: list[dict]) -> None:
    """Persist API response to cache."""
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO api_cache (cache_key, payload, fetched_at)
            VALUES (?, ?, ?)
            """,
            (cache_key, json.dumps(data), datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        logger.debug("Cached %d records under key: %s", len(data), cache_key)
    finally:
        conn.close()


def clear_cache() -> int:
    """Delete all cache entries. Returns number of rows deleted."""
    conn = _connect()
    try:
        cur = conn.execute("DELETE FROM api_cache")
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def cache_stats() -> dict:
    """Return simple stats about the cache."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT COUNT(*), MIN(fetched_at), MAX(fetched_at) FROM api_cache"
        ).fetchone()
        return {
            "total_entries": row[0],
            "oldest": row[1],
            "newest": row[2],
        }
    finally:
        conn.close()
