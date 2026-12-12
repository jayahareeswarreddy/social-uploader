"""Where secrets live. Kept outside the project folder so they never end up in git."""
import json
import os
from pathlib import Path

HOME = Path(os.environ.get("SOCIAL_UPLOADER_HOME", Path.home() / ".social-uploader"))
HOME.mkdir(parents=True, exist_ok=True)

YT_CLIENT_SECRET = HOME / "youtube_client_secret.json"   # downloaded from Google Cloud
YT_TOKEN = HOME / "youtube_token.json"                   # written by setup_youtube.py
IG_CONFIG = HOME / "instagram.json"                      # written by setup_instagram.py
LI_CONFIG = HOME / "linkedin.json"                       # written by setup_linkedin.py
HISTORY = HOME / "history.jsonl"                         # one line per upload

GRAPH_VERSION = os.environ.get("IG_GRAPH_VERSION", "v25.0")
LI_VERSION = os.environ.get("LINKEDIN_VERSION", "202606")  # YYYYMM, sent as Linkedin-Version


def load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def log_upload(entry: dict) -> None:
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
