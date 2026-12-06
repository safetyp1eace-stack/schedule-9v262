from __future__ import annotations

import re
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from typing import Any

from .config import TZ

# Official bell schedule from the 9В-262 timetable
BELLS: dict[int, dict[str, str | None]] = {
    1: {"start": "08:30", "end": "10:00", "break_after": "10 мин"},
    2: {"start": "10:10", "end": "11:40", "break_after": "20 мин"},
    3: {"start": "12:00", "end": "13:30", "break_after": "20 мин"},
    4: {"start": "13:50", "end": "15:20", "break_after": "20 мин"},
    5: {"start": "15:40", "end": "17:10", "break_after": "10 мин"},
    6: {"start": "17:20", "end": "18:50", "break_after": None},
}

DAYS_RU = [
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
]

DAYS_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

MONTHS_GENITIVE = [
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]

# Anchor from the official VK sheet: 05.12.2026 (Saturday) is Week 2.
# Monday of that week is 2026-11-30 -> Week 2.
ANCHOR_WEEK2_MONDAY = date(2026, 11, 30)

# Base 2-week schedule for group 9В-262 (verified from official sheet)
# Keys: week (1 or 2) -> weekday index (0=Mon .. 5=Sat, 6=Sun) -> list of lessons
BASE_SCHEDULE: dict[int, dict[int, list[dict[str, Any]]]] = {
    1: {
        0: [
            {"pair": 2, "subject": "История", "teacher": "Волошко Р.А.", "category": "hum", "subgroups": False},
            {"pair": 3, "subject": "Физика", "teacher": "Кноп Т.И.", "category": "sci", "subgroups": False},
            {"pair": 4, "subject": "Информатика", "teacher": "Дергачев А.И. / Анненко Е.С.", "category": "it", "subgroups": True},
            {"pair": 5, "subject": "Основы безопасности и защиты Родины", "short": "ОБЗР", "teacher": "Созинов Э.Б.", "category": "obzr", "subgroups": False},
        ],
        1: [
            {"pair": 1, "subject": "Обществознание", "teacher": "Богаченко А.А.", "category": "hum", "subgroups": False},
            {"pair": 2, "subject": "Математика", "teacher": "Дайбов В.А.", "category": "math", "subgroups": False},
            {"pair": 3, "subject": "Физическая культура", "teacher": "Моисеенко В.М. / Никифоров О.Н.", "category": "sport", "subgroups": True},
            {"pair": 4, "subject": "Физика (вх)", "teacher": "Кноп Т.И. / Демидова М.А.", "category": "sci", "subgroups": True},
        ],
        2: [
            {"pair": 1, "subject": "Математика", "teacher": "Дайбов В.А.", "category": "math", "subgroups": False},
            {"pair": 2, "subject": "Химия", "teacher": "Могильная П.Г.", "category": "sci", "subgroups": False},
            {"pair": 3, "subject": "Иностранный язык", "teacher": "Налётова Н.И. / Минаев П.В.", "category": "lang", "subgroups": True},
            {"pair": 4, "subject": "Основы безопасности и защиты Родины", "short": "ОБЗР", "teacher": "Созинов Э.Б.", "category": "obzr", "subgroups": False},
        ],
        3: [],  # Четверг — выходной по расписанию
        4: [
            {"pair": 2, "subject": "Математика", "teacher": "Дайбов В.А.", "category": "math", "subgroups": False},
            {"pair": 3, "subject": "Математика", "teacher": "Дайбов В.А.", "category": "math", "subgroups": False},
            {"pair": 4, "subject": "История", "teacher": "Волошко Р.А.", "category": "hum", "subgroups": False},
            {"pair": 5, "subject": "Биология", "teacher": "Козлова М.М.", "category": "sci", "subgroups": False},
        ],
        5: [
            {"pair": 1, "subject": "Русский язык", "teacher": "Багирова З.П.", "category": "lang", "subgroups": False},
            {"pair": 2, "subject": "Литература", "teacher": "Багирова З.П.", "category": "lang", "subgroups": False},
        ],
        6: [],
    },
    2: {
        0: [
            {"pair": 1, "subject": "История", "teacher": "Волошко Р.А.", "category": "hum", "subgroups": False},
            {"pair": 2, "subject": "Русский язык", "teacher": "Багирова З.П.", "category": "lang", "subgroups": False},
            {"pair": 3, "subject": "Физика", "teacher": "Кноп Т.И.", "category": "sci", "subgroups": False},
            {"pair": 4, "subject": "Информатика", "teacher": "Дергачев А.И. / Анненко Е.С.", "category": "it", "subgroups": True},
        ],
        1: [
            {"pair": 1, "subject": "Обществознание", "teacher": "Богаченко А.А.", "category": "hum", "subgroups": False},
            {"pair": 2, "subject": "Математика", "teacher": "Дайбов В.А.", "category": "math", "subgroups": False},
            {"pair": 3, "subject": "Физическая культура", "teacher": "Моисеенко В.М. / Никифоров О.Н.", "category": "sport", "subgroups": True},
            {"pair": 4, "subject": "Физика (вх)", "teacher": "Кноп Т.И. / Демидова М.А.", "category": "sci", "subgroups": True},
        ],
        2: [
            {"pair": 2, "subject": "Химия", "teacher": "Могильная П.Г.", "category": "sci", "subgroups": False},
            {"pair": 3, "subject": "Литература", "teacher": "Багирова З.П.", "category": "lang", "subgroups": False},
            {"pair": 4, "subject": "Биология", "teacher": "Козлова М.М.", "category": "sci", "subgroups": False},
        ],
        3: [],  # Четверг — выходной по расписанию
        4: [
            {"pair": 1, "subject": "Иностранный язык", "teacher": "Налётова Н.И. / Минаев П.В.", "category": "lang", "subgroups": True},
            {"pair": 2, "subject": "Математика", "teacher": "Дайбов В.А.", "category": "math", "subgroups": False},
            {"pair": 3, "subject": "Математика", "teacher": "Дайбов В.А.", "category": "math", "subgroups": False},
            {"pair": 4, "subject": "Основы безопасности и защиты Родины", "short": "ОБЗР", "teacher": "Созинов Э.Б.", "category": "obzr", "subgroups": False},
        ],
        5: [
            {"pair": 2, "subject": "История", "teacher": "Волошко Р.А.", "category": "hum", "subgroups": False},
            {"pair": 3, "subject": "Литература", "teacher": "Багирова З.П.", "category": "lang", "subgroups": False},
            {"pair": 4, "subject": "Информатика", "teacher": "Дергачев А.И. / Анненко Е.С.", "category": "it", "subgroups": True},
        ],
        6: [],
    },
}


def now_spb() -> datetime:
    return datetime.now(TZ)


def calc_week_number(target: date) -> int:
    """Calculate week parity (1 or 2) anchored on 2026-11-30 = Week 2."""
    monday = target - timedelta(days=target.weekday())
    delta_weeks = (monday - ANCHOR_WEEK2_MONDAY).days // 7
    return 2 if delta_weeks % 2 == 0 else 1


def format_date_ru(target: date) -> str:
    return f"{DAYS_RU[target.weekday()]}, {target.day} {MONTHS_GENITIVE[target.month]}"


def _parse_hhmm(hhmm: str) -> time:
    h, m = hhmm.split(":")
    return time(int(h), int(m))


def expand_pair_spec(spec: Any) -> list[int]:
    """Parse pair spec like 4, '3,4', '1-4', [2, 3] into a sorted list of ints."""
    if spec is None:
        return []
    if isinstance(spec, int):
        return [spec] if 1 <= spec <= 6 else []
    if isinstance(spec, list):
        out: list[int] = []
        for item in spec:
            out.extend(expand_pair_spec(item))
        return sorted(set(out))
    text = str(spec).strip()
    if not text:
        return []
    result: list[int] = []
    for part in re.split(r"[,;\s]+", text):
        if not part:
            continue
        m = re.match(r"^(\d)\s*[-–—]\s*(\d)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b:
                result.extend(range(max(1, a), min(6, b) + 1))
        elif part.isdigit():
            val = int(part)
            if 1 <= val <= 6:
                result.append(val)
    return sorted(set(result))


def _normalize_room(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip().strip("|-–—_.,:;<>[]()~=+*«»'\"\\ ")
    if not s or s.lower() in {"нет", "none", "null"}:
        return None
    low = s.lower()
    if any(w in low for w in ("д/о", "практ", "зал", "дист", "огта", "библ", "акт")):
        return s
    if not re.search(r"\d{2,}", s):
        return None
    return s


def _is_remote_room(room: str | None) -> bool:
    if not room:
        return False
    low = room.lower().replace(" ", "")
    return "д/о" in low or "дист" in low or "онлайн" in low


def _guess_category(subject: str) -> str:
    s = subject.lower()
    if "матем" in s:
        return "math"
    if "информ" in s:
        return "it"
    if "физкульт" in s or "физическая культура" in s:
        return "sport"
    if "физик" in s or "хим" in s or "биолог" in s:
        return "sci"
    if "истор" in s or "обществ" in s:
        return "hum"
    if "русск" in s or "литер" in s or "иностр" in s or "англ" in s:
        return "lang"
    return "obzr"


def build_day_schedule(
    target_date: date,
    daily_update: dict[str, Any] | None = None,
    override_week: int | None = None,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Merge base 9В-262 schedule with VK rooms & substitutions + live status."""
    now_dt = now_dt or now_spb()
    today = now_dt.date()

    # Week priority: explicit override -> VK post header -> calendar parity
    if override_week in (1, 2):
        week_num = override_week
        week_source = "manual"
    elif daily_update and daily_update.get("week_number") in (1, 2):
        week_num = int(daily_update["week_number"])
        week_source = "vk"
    else:
        week_num = calc_week_number(target_date)
        week_source = "calendar"

    weekday = target_date.weekday()
    base_list = deepcopy(BASE_SCHEDULE.get(week_num, {}).get(weekday, []))

    # Index lessons by pair number
    by_pair: dict[int, dict[str, Any]] = {}
    for item in base_list:
        p = int(item["pair"])
        by_pair[p] = {
            **item,
            "room": None,
            "is_remote": False,
            "is_substitution": False,
            "is_cancelled": False,
            "sub_note": None,
            "old_subject": None,
            "old_teacher": None,
        }

    # 1. Apply rooms from VK image 1/2
    rooms_map: dict[str, Any] = (daily_update or {}).get("rooms") or {}
    has_any_room = False
    for pair_key, raw_room in rooms_map.items():
        pair_nums = expand_pair_spec(pair_key)
        room = _normalize_room(raw_room)
        if not room:
            continue
        has_any_room = True
        for p in pair_nums:
            if p in by_pair:
                by_pair[p]["room"] = room
                by_pair[p]["is_remote"] = _is_remote_room(room)
            else:
                # Room posted for a pair not in base schedule (extra/moved class)
                by_pair[p] = {
                    "pair": p,
                    "subject": "Дополнительная пара / замена",
                    "teacher": "См. лист замен в ВК",
                    "category": "obzr",
                    "subgroups": False,
                    "room": room,
                    "is_remote": _is_remote_room(room),
                    "is_substitution": True,
                    "is_cancelled": False,
                    "sub_note": "Назначена по таблице кабинетов ВК",
                    "old_subject": None,
                    "old_teacher": None,
                }

    # 2. Apply substitutions from VK image 2/2 (ПО РАСПИСАНИЮ -> ПО ЗАМЕНЕ)
    substitutions: list[dict[str, Any]] = (daily_update or {}).get("substitutions") or []
    for sub in substitutions:
        action = str(sub.get("action") or "replace").lower().strip()
        orig_pairs = expand_pair_spec(sub.get("orig_pair") or sub.get("orig_pairs"))
        new_pairs = expand_pair_spec(sub.get("new_pair") or sub.get("new_pairs") or orig_pairs)
        new_subj = (sub.get("new_subject") or "").strip()
        new_teacher = (sub.get("new_teacher") or "").strip()
        sub_room = _normalize_room(sub.get("room"))
        note = (sub.get("note") or "").strip()

        upper_subj = new_subj.upper()
        if action == "cancel" or any(w in upper_subj for w in ("СНЯТЬ", "ОТМЕН", "НЕТ ПАР")):
            for p in orig_pairs or new_pairs:
                if p in by_pair:
                    by_pair[p]["is_cancelled"] = True
                    by_pair[p]["is_substitution"] = True
                    by_pair[p]["sub_note"] = note or "Пара снята по листу замен ВК"
                    by_pair[p]["room"] = None
            continue

        # Handle moved pair: cancel original slot if moved to a different slot
        if orig_pairs and new_pairs and set(orig_pairs) != set(new_pairs):
            for op in orig_pairs:
                if op in by_pair and op not in new_pairs:
                    by_pair[op]["is_cancelled"] = True
                    by_pair[op]["is_substitution"] = True
                    by_pair[op]["sub_note"] = f"Перенесена на {', '.join(map(str, new_pairs))} пару"

        is_assign_keyword = upper_subj in {"НАЗНАЧИТЬ", "ПРОВЕСТИ", ""}
        for p in new_pairs:
            existing = by_pair.get(p)
            if is_assign_keyword:
                subj_final = (
                    (existing["subject"] if existing else None)
                    or (sub.get("orig_subject") or "").strip()
                    or "Назначенная пара"
                )
                teacher_final = (
                    new_teacher
                    or (existing["teacher"] if existing else None)
                    or (sub.get("orig_teacher") or "").strip()
                    or "Преподаватель уточняется"
                )
                old_subj = None
                old_teacher = None
                default_note = "Дистант (Д/О) по листу замен" if _is_remote_room(sub_room) else "Назначено по листу замен ВК"
            else:
                old_subj = existing["subject"] if existing and existing["subject"] != new_subj else None
                old_teacher = existing["teacher"] if existing and new_teacher and existing["teacher"] != new_teacher else None
                subj_final = new_subj
                teacher_final = new_teacher or (existing["teacher"] if existing else "По замене")
                default_note = f"Замена (вместо: {old_subj})" if old_subj else "Замена по листу ВК"

            final_room = sub_room or (existing["room"] if existing else None)
            if final_room:
                has_any_room = True

            by_pair[p] = {
                "pair": p,
                "subject": subj_final,
                "teacher": teacher_final,
                "category": _guess_category(subj_final),
                "subgroups": existing["subgroups"] if existing and not old_subj else False,
                "room": final_room,
                "is_remote": _is_remote_room(final_room),
                "is_substitution": True,
                "is_cancelled": False,
                "sub_note": note or default_note,
                "old_subject": old_subj,
                "old_teacher": old_teacher,
            }

    # Sort and attach bell times + live status
    lessons: list[dict[str, Any]] = []
    now_t = now_dt.time()
    is_today = target_date == today
    is_past_day = target_date < today

    active_lessons_non_cancelled = [l for p, l in sorted(by_pair.items()) if not l["is_cancelled"]]
    last_end_time: time | None = None
    first_start_time: time | None = None
    if active_lessons_non_cancelled:
        first_p = active_lessons_non_cancelled[0]["pair"]
        last_p = active_lessons_non_cancelled[-1]["pair"]
        first_start_time = _parse_hhmm(BELLS[first_p]["start"])
        last_end_time = _parse_hhmm(BELLS[last_p]["end"])

    live_banner: dict[str, Any] | None = None

    for p in sorted(by_pair.keys()):
        lesson = by_pair[p]
        bell = BELLS.get(p, {"start": "17:20", "end": "18:50", "break_after": None})
        lesson["start"] = bell["start"]
        lesson["end"] = bell["end"]
        lesson["break_after"] = bell["break_after"]

        start_t = _parse_hhmm(bell["start"])
        end_t = _parse_hhmm(bell["end"])

        if lesson["is_cancelled"]:
            lesson["state"] = "cancelled"
            lesson["progress"] = 0
        elif is_past_day:
            lesson["state"] = "done"
            lesson["progress"] = 100
        elif is_today:
            if now_t >= end_t:
                lesson["state"] = "done"
                lesson["progress"] = 100
            elif start_t <= now_t < end_t:
                lesson["state"] = "active"
                total_sec = (
                    datetime.combine(today, end_t) - datetime.combine(today, start_t)
                ).total_seconds()
                passed_sec = (
                    datetime.combine(today, now_t) - datetime.combine(today, start_t)
                ).total_seconds()
                lesson["progress"] = max(2, min(99, int((passed_sec / total_sec) * 100)))
                mins_left = max(1, int((total_sec - passed_sec) // 60) + 1)
                lesson["minutes_left"] = mins_left
                live_banner = {
                    "type": "in_progress",
                    "pair": p,
                    "subject": lesson["subject"],
                    "room": lesson["room"],
                    "minutes_left": mins_left,
                    "text": f"Сейчас идёт {p} пара · осталось {mins_left} мин",
                }
            else:
                lesson["state"] = "upcoming"
                lesson["progress"] = 0
                if live_banner is None:
                    mins_until = max(
                        1,
                        int(
                            (
                                datetime.combine(today, start_t) - datetime.combine(today, now_t)
                            ).total_seconds()
                            // 60
                        )
                        + 1,
                    )
                    lesson["minutes_until"] = mins_until
                    live_banner = {
                        "type": "upcoming",
                        "pair": p,
                        "subject": lesson["subject"],
                        "room": lesson["room"],
                        "minutes_until": mins_until,
                        "text": f"Следующая: {p} пара ({bell['start']}) · через {mins_until} мин"
                        if mins_until < 180
                        else f"Начало пар в {bell['start']}",
                    }
        else:
            lesson["state"] = "upcoming"
            lesson["progress"] = 0

        lessons.append(lesson)

    today_finished = False
    if is_today:
        if not active_lessons_non_cancelled:
            today_finished = True
        elif last_end_time and now_t >= last_end_time:
            today_finished = True

    return {
        "date": target_date.isoformat(),
        "date_display": format_date_ru(target_date),
        "weekday_index": weekday,
        "weekday_name": DAYS_RU[weekday],
        "weekday_short": DAYS_SHORT[weekday],
        "week_number": week_num,
        "week_label": f"{week_num} неделя ({'нечётная' if week_num == 1 else 'чётная'})",
        "week_source": week_source,
        "is_today": is_today,
        "is_tomorrow": target_date == (today + timedelta(days=1)),
        "today_finished": today_finished,
        "lessons": lessons,
        "lessons_count": len(active_lessons_non_cancelled),
        "time_span": (
            f"{first_start_time.strftime('%H:%M')} — {last_end_time.strftime('%H:%M')}"
            if first_start_time and last_end_time
            else None
        ),
        "live_banner": live_banner,
        "has_vk_data": bool(daily_update),
        "has_rooms": has_any_room,
        "substitutions_count": len(substitutions),
        "all_substitutions_count": (daily_update or {}).get("all_substitutions_count", 0),
        "vk_post_id": (daily_update or {}).get("vk_post_id"),
        "vk_post_date": (daily_update or {}).get("vk_post_date"),
        "vk_photos": (daily_update or {}).get("photo_urls") or [],
        "source": (daily_update or {}).get("source"),
        "updated_at": (daily_update or {}).get("updated_at"),
    }


def get_full_week_base(week_num: int) -> list[dict[str, Any]]:
    """Return static Mon-Sat base schedule for Week 1 or Week 2."""
    days = []
    for day_idx in range(6):
        raw = BASE_SCHEDULE.get(week_num, {}).get(day_idx, [])
        enriched = []
        for item in raw:
            bell = BELLS[item["pair"]]
            enriched.append({**item, "start": bell["start"], "end": bell["end"], "break_after": bell["break_after"]})
        days.append(
            {
                "weekday_index": day_idx,
                "weekday_name": DAYS_RU[day_idx],
                "weekday_short": DAYS_SHORT[day_idx],
                "lessons": enriched,
                "lessons_count": len(enriched),
                "time_span": f"{enriched[0]['start']} — {enriched[-1]['end']}" if enriched else None,
            }
        )
    return days
