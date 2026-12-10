"""Settings from the environment (.env of docker compose)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
TODO_FILE = Path(os.environ.get("TODO_FILE", DATA_DIR / "todo.txt"))
# Bearer token of the API, the PWA and the `todo` command
ACCESS_TOKEN = os.environ.get("TODO_TOKEN", "")
LOCAL_TZ = ZoneInfo(os.environ.get("TZ_NAME", "Europe/Rome"))
WEB_DIR = Path(__file__).resolve().parent / "web"

# --- planner ---
VAULT_DIR = Path(os.environ.get("VAULT_DIR_IN_CONTAINER", "/vault"))
GOALS_NOTE = os.environ.get("GOALS_NOTE", "Carriera/Piano d'azione dic 2026 - lug 2027.md")
LEISURE_DIRS = ("Consoom", "Hobbies")
STATE_DIR = Path(os.environ.get("STATE_DIR", DATA_DIR / "planner"))

MCP_HEALTH_URL = os.environ.get("MCP_HEALTH_URL", "")
MCP_HEALTH_TOKEN = os.environ.get("MCP_HEALTH_TOKEN", "")
MCP_TIME_URL = os.environ.get("MCP_TIME_URL", "")
MCP_TIME_TOKEN = os.environ.get("MCP_TIME_TOKEN", "")

CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "")          # empty = Claude Code's default
CLAUDE_TIMEOUT = int(os.environ.get("CLAUDE_TIMEOUT", "240"))
CLAUDE_ENABLED = os.environ.get("CLAUDE_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")

# the day: work hours on weekdays, end of the day; when evening leisure starts
WORK_DAYS = {int(d) for d in os.environ.get("WORK_DAYS", "0,1,2,3,4").split(",") if d.strip()}   # 0 = Monday
WORK_HOURS = os.environ.get("WORK_HOURS", "09:00-18:00")
DAY_START = os.environ.get("DAY_START", "08:00")
DAY_END = os.environ.get("DAY_END", "23:00")
EVENING_LEISURE = os.environ.get("EVENING_LEISURE", "21:30")

# scheduler (local time); a job missed because the PC was off runs at start-up, if it is still the same day
DAY_PLAN_AT = os.environ.get("DAY_PLAN_AT", "07:30")
CLOSE_AT = os.environ.get("CLOSE_AT", "21:30")
WEEK_PLAN_AT = os.environ.get("WEEK_PLAN_AT", "18:00")     # on Sunday
SCHEDULER = os.environ.get("SCHEDULER", "1").strip().lower() not in ("0", "false", "no", "off")
MAX_QUESTIONS_PER_DAY = 3


def now():
    """Local time now (patched in the tests)."""
    from datetime import datetime
    return datetime.now(LOCAL_TZ)

# Web Push (VAPID): keys from .env, or generated once into STATE_DIR/vapid.json
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
# contact of the VAPID claims: mailto:… or https://host with no path (py_vapid refuses a path)
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "https://github.com")
