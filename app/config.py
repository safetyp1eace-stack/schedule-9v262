from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

GROUP_NAME = os.getenv("GROUP_NAME", "9В-262").strip()
COLLEGE_NAME = os.getenv("COLLEGE_NAME", "АУГСГиП · МИС, ЛиДС").strip()

# Official VK group: https://vk.com/club187395167
VK_GROUP_ID = int(os.getenv("VK_GROUP_ID", "-187395167"))
VK_GROUP_URL = os.getenv("VK_GROUP_URL", "https://vk.com/club187395167").strip()
VK_SERVICE_TOKEN = os.getenv("VK_SERVICE_TOKEN", "").strip()

# Free Gemini API key from https://aistudio.google.com/apikey
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

SYNC_INTERVAL_MINUTES = max(5, int(os.getenv("SYNC_INTERVAL_MINUTES", "15")))
ADMIN_PIN = os.getenv("ADMIN_PIN", "").strip()

TIMEZONE_NAME = os.getenv("TIMEZONE_NAME", "Europe/Moscow").strip()
TZ = ZoneInfo(TIMEZONE_NAME)

DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR = DATA_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "schedule.db")))
