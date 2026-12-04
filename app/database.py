from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from .config import DB_PATH, TZ


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS daily_updates (
                date_iso TEXT PRIMARY KEY,
                week_number INTEGER,
                rooms_json TEXT NOT NULL DEFAULT '{}',
                substitutions_json TEXT NOT NULL DEFAULT '[]',
                all_substitutions_count INTEGER NOT NULL DEFAULT 0,
                vk_post_id INTEGER,
                vk_post_date INTEGER,
                vk_post_text TEXT DEFAULT '',
                photo_urls_json TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL DEFAULT 'vk_ai',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS parsed_posts (
                vk_post_id INTEGER PRIMARY KEY,
                date_iso TEXT,
                parsed_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ok'
            );

            CREATE TABLE IF NOT EXISTS sync_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        # Seed the verified Saturday 05.12.2026 schedule from user's official VK sheets
        # so the website works immediately out of the box even before VK_SERVICE_TOKEN is set.
        existing = conn.execute(
            "SELECT date_iso FROM daily_updates WHERE date_iso = ?", ("2026-12-05",)
        ).fetchone()
        if not existing:
            now_iso = datetime.now(TZ).isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO daily_updates (
                    date_iso, week_number, rooms_json, substitutions_json,
                    all_substitutions_count, vk_post_id, vk_post_date, vk_post_text,
                    photo_urls_json, source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "2026-12-05",
                    2,
                    json.dumps(
                        {"1": None, "2": "128", "3": "231", "4": "336-2, 330", "5": None},
                        ensure_ascii=False,
                    ),
                    json.dumps([], ensure_ascii=False),
                    10,
                    None,
                    None,
                    "05.12.2026 г. СУББОТА (2 неделя) — загружено со скринов группы МИС, ЛиДС",
                    json.dumps([], ensure_ascii=False),
                    "seed",
                    now_iso,
                ),
            )


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "date_iso": row["date_iso"],
        "week_number": row["week_number"],
        "rooms": json.loads(row["rooms_json"] or "{}"),
        "substitutions": json.loads(row["substitutions_json"] or "[]"),
        "all_substitutions_count": row["all_substitutions_count"],
        "vk_post_id": row["vk_post_id"],
        "vk_post_date": row["vk_post_date"],
        "vk_post_text": row["vk_post_text"],
        "photo_urls": json.loads(row["photo_urls_json"] or "[]"),
        "source": row["source"],
        "updated_at": row["updated_at"],
    }


def get_daily_update(date_iso: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM daily_updates WHERE date_iso = ?", (date_iso,)
        ).fetchone()
    return _row_to_dict(row)


def get_latest_daily_updates(limit: int = 10) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM daily_updates ORDER BY date_iso DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_row_to_dict(r) for r in rows if r is not None]


def upsert_daily_update(
    *,
    date_iso: str,
    week_number: int | None,
    rooms: dict[str, Any],
    substitutions: list[dict[str, Any]],
    all_substitutions_count: int = 0,
    vk_post_id: int | None = None,
    vk_post_date: int | None = None,
    vk_post_text: str = "",
    photo_urls: list[str] | None = None,
    source: str = "vk_ai",
) -> None:
    now_iso = datetime.now(TZ).isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO daily_updates (
                date_iso, week_number, rooms_json, substitutions_json,
                all_substitutions_count, vk_post_id, vk_post_date, vk_post_text,
                photo_urls_json, source, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date_iso) DO UPDATE SET
                week_number = COALESCE(excluded.week_number, daily_updates.week_number),
                rooms_json = CASE WHEN excluded.rooms_json != '{}' THEN excluded.rooms_json ELSE daily_updates.rooms_json END,
                substitutions_json = CASE WHEN excluded.source != 'vk_photos_only' THEN excluded.substitutions_json ELSE daily_updates.substitutions_json END,
                all_substitutions_count = CASE WHEN excluded.source != 'vk_photos_only' THEN excluded.all_substitutions_count ELSE daily_updates.all_substitutions_count END,
                vk_post_id = COALESCE(excluded.vk_post_id, daily_updates.vk_post_id),
                vk_post_date = COALESCE(excluded.vk_post_date, daily_updates.vk_post_date),
                vk_post_text = CASE WHEN excluded.vk_post_text != '' THEN excluded.vk_post_text ELSE daily_updates.vk_post_text END,
                photo_urls_json = CASE WHEN excluded.photo_urls_json != '[]' THEN excluded.photo_urls_json ELSE daily_updates.photo_urls_json END,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (
                date_iso,
                week_number,
                json.dumps(rooms, ensure_ascii=False),
                json.dumps(substitutions, ensure_ascii=False),
                int(all_substitutions_count or 0),
                vk_post_id,
                vk_post_date,
                vk_post_text or "",
                json.dumps(photo_urls or [], ensure_ascii=False),
                source,
                now_iso,
            ),
        )


def is_post_parsed(vk_post_id: int, require_ai: bool = False) -> bool:
    with _connect() as conn:
        row = conn.execute(
            "SELECT status FROM parsed_posts WHERE vk_post_id = ?", (vk_post_id,)
        ).fetchone()
    if row is None:
        return False
    if require_ai and row["status"] == "photos_only":
        return False
    return True


def mark_post_parsed(vk_post_id: int, date_iso: str | None, status: str = "ok") -> None:
    now_iso = datetime.now(TZ).isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO parsed_posts (vk_post_id, date_iso, parsed_at, status)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(vk_post_id) DO UPDATE SET
                date_iso = excluded.date_iso,
                parsed_at = excluded.parsed_at,
                status = excluded.status
            """,
            (vk_post_id, date_iso, now_iso, status),
        )


def set_meta(key: str, value: str) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO sync_meta (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )


def get_all_meta() -> dict[str, str]:
    with _connect() as conn:
        rows = conn.execute("SELECT key, value FROM sync_meta").fetchall()
    return {row["key"]: row["value"] for row in rows}
