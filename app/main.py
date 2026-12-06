from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import (
    ADMIN_PIN,
    BASE_DIR,
    COLLEGE_NAME,
    GEMINI_API_KEY,
    GROUP_NAME,
    SYNC_INTERVAL_MINUTES,
    UPLOADS_DIR,
    VK_GROUP_URL,
    VK_SERVICE_TOKEN,
)
from .database import (
    get_all_meta,
    get_daily_update,
    get_latest_daily_updates,
    init_db,
    upsert_daily_update,
)
from .ocr_parser import is_local_ocr_available, parse_schedule_images_locally
from .schedule_data import (
    BELLS,
    build_day_schedule,
    calc_week_number,
    get_full_week_base,
    now_spb,
)
from .vk_parser import parse_images_with_gemini, sync_from_vk

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("schedule.main")

_last_manual_sync_ts = 0.0
_sync_lock = asyncio.Lock()


async def _background_sync_loop() -> None:
    # Let Uvicorn pass Render /health immediately before heavy OCR runs
    await asyncio.sleep(3)
    while True:
        try:
            async with _sync_lock:
                res = await sync_from_vk(force=False)
                logger.info("Background VK sync finished: %s", res.get("status"))
        except Exception:
            logger.exception("Unhandled error in background VK sync loop")
        await asyncio.sleep(SYNC_INTERVAL_MINUTES * 60)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    task = asyncio.create_task(_background_sync_loop())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(
    title=f"Расписание {GROUP_NAME}",
    description="Онлайн-расписание с автообновлением кабинетов и замен из ВК",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "group_name": GROUP_NAME,
            "college_name": COLLEGE_NAME,
            "vk_group_url": VK_GROUP_URL,
        },
    )


@app.get("/health")
async def health():
    now_dt = now_spb()
    return {
        "status": "ok",
        "group": GROUP_NAME,
        "time_spb": now_dt.isoformat(timespec="seconds"),
    }


@app.get("/api/overview")
async def api_overview():
    now_dt = now_spb()
    today_date = now_dt.date()
    tomorrow_date = today_date + timedelta(days=1)

    # If tomorrow is Sunday, also calculate next Monday so the student can see Monday immediately!
    next_study_date = tomorrow_date
    if next_study_date.weekday() == 6:
        next_study_date = tomorrow_date + timedelta(days=1)

    today_upd = get_daily_update(today_date.isoformat())
    tomorrow_upd = get_daily_update(tomorrow_date.isoformat())
    next_study_upd = (
        get_daily_update(next_study_date.isoformat())
        if next_study_date != tomorrow_date
        else tomorrow_upd
    )

    today_sched = build_day_schedule(today_date, today_upd, now_dt=now_dt)
    tomorrow_sched = build_day_schedule(tomorrow_date, tomorrow_upd, now_dt=now_dt)
    next_study_sched = (
        build_day_schedule(next_study_date, next_study_upd, now_dt=now_dt)
        if next_study_date != tomorrow_date
        else tomorrow_sched
    )

    # Smart default view: never make the user wait until 00:00!
    # If today's classes are finished (or today is a day off) and tomorrow/next study day has classes or VK data -> recommend tomorrow!
    recommended_tab = "today"
    auto_reason = None
    if today_sched["today_finished"]:
        if next_study_sched["has_vk_data"] or next_study_sched["lessons_count"] > 0:
            recommended_tab = "tomorrow"
            if tomorrow_date.weekday() == 6:
                auto_reason = "Пары на сегодня закончились · завтра воскресенье, показываем понедельник"
            else:
                auto_reason = (
                    "Пары на сегодня закончились · кабинеты на завтра уже загружены"
                    if tomorrow_sched["has_rooms"]
                    else "Пары на сегодня закончились · открыто расписание на завтра"
                )

    recent_updates = get_latest_daily_updates(limit=14)
    updates_by_date = {u["date_iso"]: u for u in recent_updates}
    meta = get_all_meta()

    # Build a 7-day rolling strip (yesterday .. +5 days) for quick date picking
    upcoming_days = []
    for offset in range(0, 7):
        d = today_date + timedelta(days=offset)
        upd = updates_by_date.get(d.isoformat())
        sched = build_day_schedule(d, upd, now_dt=now_dt)
        upcoming_days.append(
            {
                "date": d.isoformat(),
                "day_num": d.day,
                "weekday_short": sched["weekday_short"],
                "weekday_name": sched["weekday_name"],
                "week_number": sched["week_number"],
                "lessons_count": sched["lessons_count"],
                "has_rooms": sched["has_rooms"],
                "substitutions_count": sched["substitutions_count"],
            }
        )

    return {
        "group_name": GROUP_NAME,
        "college_name": COLLEGE_NAME,
        "vk_group_url": VK_GROUP_URL,
        "now_iso": now_dt.isoformat(timespec="seconds"),
        "now_hhmm": now_dt.strftime("%H:%M"),
        "current_week": today_sched["week_number"],
        "recommended_tab": recommended_tab,
        "auto_reason": auto_reason,
        "tomorrow_is_sunday": tomorrow_date.weekday() == 6,
        "today": today_sched,
        "tomorrow": next_study_sched,
        "calendar_tomorrow": tomorrow_sched,
        "upcoming_days": upcoming_days,
        "weeks": {
            "1": get_full_week_base(1),
            "2": get_full_week_base(2),
        },
        "bells": BELLS,
        "sync": {
            "vk_configured": bool(VK_SERVICE_TOKEN),
            "vk_token_len": len(VK_SERVICE_TOKEN),
            "gemini_configured": bool(GEMINI_API_KEY),
            "ocr_available": bool(GEMINI_API_KEY or is_local_ocr_available()),
            "admin_pin_required": bool(ADMIN_PIN),
            "interval_minutes": SYNC_INTERVAL_MINUTES,
            "last_sync_at": meta.get("last_sync_at"),
            "last_sync_status": meta.get("last_sync_status", "idle"),
            "last_sync_error": meta.get("last_sync_error", ""),
        },
    }


@app.get("/api/day/{date_iso}")
async def api_day(date_iso: str):
    try:
        target = date.fromisoformat(date_iso)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Неверный формат даты (нужен YYYY-MM-DD)") from exc
    upd = get_daily_update(target.isoformat())
    return build_day_schedule(target, upd, now_dt=now_spb())


@app.post("/api/sync")
async def api_sync(force: bool = False):
    global _last_manual_sync_ts
    now_ts = time.monotonic()
    if now_ts - _last_manual_sync_ts < 20 and not force:
        return JSONResponse(
            status_code=200,
            content={
                "status": "throttled",
                "message": "Только что обновляли — подожди 20 секунд",
            },
        )
    _last_manual_sync_ts = now_ts
    async with _sync_lock:
        result = await sync_from_vk(force=force)
    return result


@app.post("/api/manual-update")
async def api_manual_update(
    pin: str = Form(""),
    date_iso: str = Form(""),
    week_number: str = Form(""),
    rooms_json: str = Form(""),
    substitutions_json: str = Form(""),
    files: list[UploadFile] = File(default=[]),
):
    """Allow uploading VK screenshots (auto-parsed via Gemini if configured) or manual room entry."""
    if ADMIN_PIN and pin.strip() != ADMIN_PIN:
        raise HTTPException(status_code=403, detail="Неверный PIN-код")

    saved_urls: list[str] = []
    image_payloads: list[tuple[bytes, str]] = []

    for f in files[:3]:
        if not f.filename:
            continue
        raw = await f.read()
        if not raw:
            continue
        ext = Path(f.filename).suffix.lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
            ext = ".jpg"
        out_name = f"{uuid.uuid4().hex[:12]}{ext}"
        (UPLOADS_DIR / out_name).write_bytes(raw)
        saved_urls.append(f"/uploads/{out_name}")
        image_payloads.append((raw, f.content_type or "image/jpeg"))

    # Path A: Images uploaded + auto-OCR (Gemini if set, else built-in keyless OCR)
    if image_payloads and (GEMINI_API_KEY or is_local_ocr_available()) and not rooms_json.strip():
        try:
            if GEMINI_API_KEY:
                parsed = await parse_images_with_gemini(image_payloads)
                src = "upload_ai"
            else:
                parsed = await asyncio.to_thread(parse_schedule_images_locally, image_payloads)
                src = "upload_ocr"
            resolved_date = (parsed.get("date_iso") or date_iso or "").strip()
            if not resolved_date:
                raise HTTPException(status_code=400, detail="Не удалось определить дату на картинке — укажи дату вручную")
            wk = parsed.get("week_number")
            if wk not in (1, 2):
                wk = int(week_number) if week_number in ("1", "2") else calc_week_number(date.fromisoformat(resolved_date))

            upsert_daily_update(
                date_iso=resolved_date,
                week_number=wk,
                rooms=parsed.get("rooms") or {},
                substitutions=parsed.get("substitutions") or [],
                all_substitutions_count=int(parsed.get("all_substitutions_count") or 0),
                photo_urls=saved_urls,
                source=src,
            )
            return {"status": "ok", "mode": "ai", "date_iso": resolved_date, "parsed": parsed}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Ошибка распознавания: {exc}") from exc

    # Path B: Manual rooms/substitutions + optional screenshots
    if not date_iso.strip():
        raise HTTPException(status_code=400, detail="Укажи дату (YYYY-MM-DD)")
    try:
        parsed_date = date.fromisoformat(date_iso.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Неверный формат даты") from exc

    try:
        rooms = json.loads(rooms_json) if rooms_json.strip() else {}
        subs = json.loads(substitutions_json) if substitutions_json.strip() else []
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Некорректный JSON: {exc}") from exc

    wk = int(week_number) if week_number in ("1", "2") else calc_week_number(parsed_date)
    upsert_daily_update(
        date_iso=parsed_date.isoformat(),
        week_number=wk,
        rooms=rooms,
        substitutions=subs,
        all_substitutions_count=len(subs),
        photo_urls=saved_urls,
        source="manual",
    )
    return {"status": "ok", "mode": "manual", "date_iso": parsed_date.isoformat()}
