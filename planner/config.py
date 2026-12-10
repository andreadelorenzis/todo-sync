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
