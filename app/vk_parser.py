from __future__ import annotations

import asyncio
import base64
import gc
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

import httpx

from .config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GROUP_NAME,
    TZ,
    VK_GROUP_ID,
    VK_SERVICE_TOKEN,
)
from .database import (
    is_post_parsed,
    mark_post_parsed,
    set_meta,
    upsert_daily_update,
)
from .ocr_parser import is_local_ocr_available, parse_schedule_images_locally
from .schedule_data import calc_week_number

logger = logging.getLogger("schedule.vk_parser")

VK_API_URLS = [
    "https://api.vk.com/method/wall.get",
    "https://api.vk.ru/method/wall.get",
]
VK_API_VERSION = "5.199"

GEMINI_PROMPT = f"""Ты точный парсер расписания колледжа СПб ГБПОУ АУГСГиП (отделение МИС, ЛиДС) для учебной группы **{GROUP_NAME}**.

Тебе переданы фотографии из поста ВКонтакте (обычно 1-я картинка — таблица кабинетов по группам, 2-я картинка — лист замен «ПО РАСПИСАНИЮ / ПО ЗАМЕНЕ»).

Твоя задача — ВНИМАТЕЛЬНО прочитать картинки и вернуть ТОЛЬКО валидный JSON по схеме ниже.

Правила:
1. Найди сверху таблицы дату и номер недели, например: `05.12.2026 г. СУББОТА (2 неделя)`.
   - `date_iso`: формат `YYYY-MM-DD` (если на картинке нет расписания/даты, верни `null`).
   - `week_number`: число `1` или `2` (если не указано, `null`).
2. В таблице кабинетов (где колонки `группа | 1 пара | 2 пара | 3 пара | 4 пара | 5 пара | 6 пара`):
   - Найди СТРОГО строку `{GROUP_NAME}`! НЕ путай её с соседними строками `9В-261`, `9В-251`, `9В-252`, `9В-241`, `9В-242` и др.!
   - Для каждой пары `"1"`..`"6"` выпиши ровно то, что написано в ячейке (например `"146"`, `"313"`, `"336-2, 210"`, `"Д/О"`, `"Практика"`). Если там прочерк `-` или пусто — поставь `null`.
3. В листе замен (таблица `ПО РАСПИСАНИЮ` | `ПО ЗАМЕНЕ` с колонками `№ | гр. | пара | предмет | преподаватель | пара | предмет | преподаватель | ауд.`):
   - Посчитай `all_substitutions_count` — сколько всего строк замен в этой таблице по всем группам.
   - Найди ВСЕ строки, где в колонке `гр.` указана группа `{GROUP_NAME}` (или список групп, содержащий `{GROUP_NAME}`).
   - Если строк для `{GROUP_NAME}` нет — верни пустой массив `"substitutions": []`.
   - Если есть, для каждой строки заполни:
     - `orig_pair`: строка из левой колонки `пара` (например `"3"` или `"3,4"` или `"1-4"`)
     - `orig_subject`: предмет из левой части
     - `orig_teacher`: преподаватель из левой части
     - `new_pair`: строка из правой колонки `пара`
     - `new_subject`: предмет из правой части (например `"НАЗНАЧИТЬ"`, `"СНЯТЬ"`, `"Физика"`)
     - `new_teacher`: преподаватель из правой части (или `""`)
     - `room`: аудитория из правой колонки `ауд.` (например `"339-1"`, `"143,147"`, `"Д/О"`, или `null`)
     - `action`: одно из `"replace"`, `"cancel"`, `"assign"`, `"remote"`, `"move"`
     - `note`: краткий поясняющий комментарий по-русски.

Верни строго JSON такого вида:
{{
  "is_schedule_post": true,
  "date_iso": "2026-12-05",
  "week_number": 2,
  "rooms": {{
    "1": null,
    "2": "146",
    "3": "313",
    "4": "336-2, 210",
    "5": null,
    "6": null
  }},
  "substitutions": [],
  "all_substitutions_count": 10
}}
"""


def _extract_best_photo_url(photo_obj: dict[str, Any]) -> str | None:
    sizes = photo_obj.get("sizes") or []
    if not sizes:
        return None
    best = max(sizes, key=lambda s: int(s.get("width", 0)) * int(s.get("height", 0)))
    return best.get("url")


def _is_likely_schedule_post(text: str, photos_count: int) -> bool:
    """Filter out unrelated announcements (e.g. passport reminders) before calling Vision AI."""
    if photos_count <= 0:
        return False
    low = text.lower()
    if any(k in low for k in ("замен", "распис", "кабинет", "аудитор", "недел")):
        return True
    if re.search(r"\b\d{1,2}\.\d{1,2}(?:\.\d{2,4})?\b", low):
        return True
    # Posts with 2+ photos and empty text are often raw schedule sheets
    return photos_count >= 2 and len(low.strip()) < 40


_RU_MONTHS_RX = {
    "январ": 1,
    "феврал": 2,
    "март": 3,
    "апрел": 4,
    "ма": 5,
    "июн": 6,
    "июл": 7,
    "август": 8,
    "сентябр": 9,
    "октябр": 10,
    "ноябр": 11,
    "декабр": 12,
}


def _extract_date_from_text(text: str, post_ts: int | None = None) -> tuple[str | None, int | None]:
    """Regex parser for VK post text like 'замены на 05.12 сб' or 'Замены на понедельник, 7декабря'."""
    date_iso = None
    week_num = None
    post_dt = datetime.fromtimestamp(post_ts, tz=TZ) if post_ts else datetime.now(TZ)

    m_full = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", text)
    if m_full:
        d, mo, y = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        if y < 100:
            y += 2000
        try:
            date_iso = date(y, mo, d).isoformat()
        except ValueError:
            date_iso = None
    else:
        m_short = re.search(r"\b(\d{1,2})\.(\d{1,2})\b", text)
        if m_short:
            d, mo = int(m_short.group(1)), int(m_short.group(2))
            y = post_dt.year
            if post_dt.month == 12 and mo == 1:
                y += 1
            elif post_dt.month == 1 and mo == 12:
                y -= 1
            try:
                date_iso = date(y, mo, d).isoformat()
            except ValueError:
                date_iso = None
        else:
            # Handle Russian month words with or without space: "7декабря", "7 декабря"
            m_word = re.search(
                r"\b(\d{1,2})\s*(январ[яь]?|феврал[яь]?|март[а]?|апрел[яь]?|ма[яй]|июн[яь]?|июл[яь]?|август[а]?|сентябр[яь]?|октябр[яь]?|ноябр[яь]?|декабр[яь]?)",
                text,
                flags=re.IGNORECASE,
            )
            if m_word:
                d = int(m_word.group(1))
                word_low = m_word.group(2).lower()
                mo = next((num for stem, num in _RU_MONTHS_RX.items() if word_low.startswith(stem)), 0)
                if mo:
                    y = post_dt.year
                    if post_dt.month == 12 and mo == 1:
                        y += 1
                    elif post_dt.month == 1 and mo == 12:
                        y -= 1
                    try:
                        date_iso = date(y, mo, d).isoformat()
                    except ValueError:
                        date_iso = None

    m_week = re.search(r"([12])\s*недел", text, flags=re.IGNORECASE)
    if m_week:
        week_num = int(m_week.group(1))

    # If no explicit date in text, schedule posts published after 11:00 are almost always for tomorrow
    if not date_iso and post_ts:
        target = post_dt.date() + timedelta(days=1) if post_dt.hour >= 11 else post_dt.date()
        if target.weekday() == 6:
            target += timedelta(days=1)
        date_iso = target.isoformat()

    return date_iso, week_num


async def fetch_vk_wall_posts(count: int = 8) -> list[dict[str, Any]]:
    if not VK_SERVICE_TOKEN:
        return []
    params = {
        "owner_id": VK_GROUP_ID,
        "count": count,
        "v": VK_API_VERSION,
        "access_token": VK_SERVICE_TOKEN,
    }
    payload = None
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=20.0) as client:
        for api_url in VK_API_URLS:
            try:
                resp = await client.get(api_url, params=params)
                resp.raise_for_status()
                payload = resp.json()
                break
            except Exception as exc:
                last_exc = exc
                continue
    if payload is None:
        raise RuntimeError(f"VK API недоступен: {last_exc}")

    if "error" in payload:
        err = payload["error"]
        raise RuntimeError(f"VK API error {err.get('error_code')}: {err.get('error_msg')}")

    items = payload.get("response", {}).get("items", [])
    posts: list[dict[str, Any]] = []
    for item in items:
        photos: list[str] = []
        for att in item.get("attachments") or []:
            if att.get("type") == "photo":
                url = _extract_best_photo_url(att.get("photo") or {})
                if url:
                    photos.append(url)
        posts.append(
            {
                "id": int(item["id"]),
                "date": int(item.get("date", 0)),
                "text": (item.get("text") or "").strip(),
                "is_pinned": bool(item.get("is_pinned")),
                "photos": photos,
            }
        )
    return posts


async def parse_images_with_gemini(
    images: list[tuple[bytes, str]],
    post_text: str = "",
) -> dict[str, Any]:
    """Send 1-3 schedule images to Gemini Vision API and return structured JSON."""
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    parts: list[dict[str, Any]] = [{"text": GEMINI_PROMPT}]
    if post_text:
        parts.append({"text": f"Текст поста ВК (подсказка):\n{post_text}"})

    for raw_bytes, mime in images:
        parts.append(
            {
                "inline_data": {
                    "mime_type": mime or "image/jpeg",
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                }
            }
        )

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    )
    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }

    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, json=body)
        resp.raise_for_status()
        data = resp.json()

    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini returned no candidates")
    text_out = candidates[0]["content"]["parts"][0]["text"]

    # Strip potential markdown fences just in case
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text_out.strip(), flags=re.S)
    parsed = json.loads(cleaned)
    return parsed


async def _download_photos(urls: list[str]) -> list[tuple[bytes, str]]:
    result: list[tuple[bytes, str]] = []
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        for url in urls[:4]:
            r = await client.get(url)
            r.raise_for_status()
            ctype = r.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            result.append((r.content, ctype or "image/jpeg"))
    return result


async def sync_from_vk(force: bool = False) -> dict[str, Any]:
    """Pull latest posts from vk.com/club187395167 and parse schedule photos."""
    now_iso = datetime.now(TZ).isoformat(timespec="seconds")

    if not VK_SERVICE_TOKEN:
        set_meta("last_sync_at", now_iso)
        set_meta("last_sync_status", "waiting_token")
        set_meta("last_sync_error", "")
        return {
            "status": "waiting_token",
            "message": "Добавь VK_SERVICE_TOKEN в переменные окружения для автосинхронизации с ВК",
            "updated_dates": [],
        }

    try:
        posts = await fetch_vk_wall_posts(count=8)
    except Exception as exc:
        logger.exception("Failed fetching VK wall")
        set_meta("last_sync_at", now_iso)
        set_meta("last_sync_status", "error")
        set_meta("last_sync_error", str(exc))
        return {"status": "error", "message": str(exc), "updated_dates": []}

    updated_dates: list[str] = []
    skipped = 0
    errors: list[str] = []
    processed_schedule_posts = 0

    for post in posts:
        post_id = post["id"]
        photos = post["photos"]

        # Skip text-only posts or unrelated announcements (like passport reminders)
        if not _is_likely_schedule_post(post["text"], len(photos)):
            continue

        # Only parse the latest 3 schedule posts to keep RAM & startup fast on free hosting
        if processed_schedule_posts >= 3:
            break
        processed_schedule_posts += 1

        if not force and is_post_parsed(post_id, require_ai=bool(GEMINI_API_KEY or is_local_ocr_available())):
            skipped += 1
            continue

        try:
            parsed = None
            source_tag = "vk_ocr"

            if GEMINI_API_KEY:
                images = await _download_photos(photos)
                parsed = await parse_images_with_gemini(images, post_text=post["text"])
                source_tag = "vk_ai"
                del images
            elif is_local_ocr_available():
                images = await _download_photos(photos)
                # Run CPU-bound OCR in a worker thread so FastAPI /health NEVER blocks!
                parsed = await asyncio.to_thread(parse_schedule_images_locally, images)
                source_tag = "vk_ocr"
                del images
                gc.collect()

            if parsed is not None:
                # Fallback to post text date if OCR missed header date
                fallback_date, fallback_wk = _extract_date_from_text(post["text"], post["date"])
                date_iso = (parsed.get("date_iso") or fallback_date or "").strip()
                if not parsed.get("is_schedule_post") and not parsed.get("rooms"):
                    mark_post_parsed(post_id, None, status="not_schedule")
                    continue
                if not date_iso:
                    mark_post_parsed(post_id, None, status="no_date")
                    continue

                week_num = parsed.get("week_number") or fallback_wk
                if week_num not in (1, 2):
                    try:
                        week_num = calc_week_number(date.fromisoformat(date_iso))
                    except ValueError:
                        week_num = None

                upsert_daily_update(
                    date_iso=date_iso,
                    week_number=week_num,
                    rooms=parsed.get("rooms") or {},
                    substitutions=parsed.get("substitutions") or [],
                    all_substitutions_count=int(parsed.get("all_substitutions_count") or 0),
                    vk_post_id=post_id,
                    vk_post_date=post["date"],
                    vk_post_text=post["text"],
                    photo_urls=photos,
                    source=source_tag,
                )
                mark_post_parsed(post_id, date_iso, status="ok")
                updated_dates.append(date_iso)
            else:
                # Fallback if no OCR engine is available at all
                date_iso, week_num = _extract_date_from_text(post["text"], post["date"])
                if not date_iso:
                    mark_post_parsed(post_id, None, status="no_date")
                    continue
                upsert_daily_update(
                    date_iso=date_iso,
                    week_number=week_num,
                    rooms={},
                    substitutions=[],
                    all_substitutions_count=0,
                    vk_post_id=post_id,
                    vk_post_date=post["date"],
                    vk_post_text=post["text"],
                    photo_urls=photos,
                    source="vk_photos_only",
                )
                mark_post_parsed(post_id, date_iso, status="photos_only")
                updated_dates.append(date_iso)
        except Exception as exc:
            logger.exception("Error parsing VK post %s", post_id)
            errors.append(f"post {post_id}: {exc}")

    status = "ok" if not errors else ("partial" if updated_dates else "error")
    set_meta("last_sync_at", now_iso)
    set_meta("last_sync_status", status)
    set_meta("last_sync_error", "; ".join(errors)[:500])

    return {
        "status": status,
        "updated_dates": updated_dates,
        "skipped": skipped,
        "errors": errors,
    }
