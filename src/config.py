"""Қолданба конфигурациясы (.env және жолдар)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv_if_available() -> None:
    env_path = BASE_DIR / ".env"
    try:
        from dotenv import load_dotenv  # type: ignore

        if env_path.exists():
            load_dotenv(env_path)
        return
    except ImportError:
        pass

    # python-dotenv орнатылмаған болса да қарапайым парсер
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "иә", "ия"}


def _parse_user_ids(value: str | None) -> set[int]:
    if not value:
        return set()
    ids: set[int] = set()
    for part in value.replace(";", ",").split(","):
        item = part.strip()
        if item.isdigit():
            ids.add(int(item))
    return ids


@dataclass
class Settings:
    telegram_bot_token: str = ""
    telegram_allowed_user_ids: set[int] = field(default_factory=set)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    mektep_url: str = "https://mektep.edu.kz/"
    mektep_profile: str = "mektep"
    dry_run: bool = False
    auto_save: bool = False
    match_threshold: float = 0.78
    watch_interval_seconds: float = 3.0
    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8765
    data_dir: Path = BASE_DIR / "data"
    selectors_path: Path = BASE_DIR / "config" / "selectors.json"
    mock_journal_path: Path = BASE_DIR / "mock_journal" / "index.html"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "queue.db"

    @property
    def photos_dir(self) -> Path:
        return self.data_dir / "photos"

    @property
    def browser_profile_dir(self) -> Path:
        return self.data_dir / "browser_profile"

    @property
    def screenshots_dir(self) -> Path:
        return self.data_dir / "screenshots"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.photos_dir.mkdir(parents=True, exist_ok=True)
        self.browser_profile_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    _load_dotenv_if_available()
    data_dir_raw = os.getenv("DATA_DIR", "data").strip() or "data"
    data_dir = Path(data_dir_raw)
    if not data_dir.is_absolute():
        data_dir = BASE_DIR / data_dir

    try:
        match_threshold = float(os.getenv("MATCH_THRESHOLD", "0.78"))
    except ValueError:
        match_threshold = 0.78

    try:
        watch_interval = float(os.getenv("WATCH_INTERVAL_SECONDS", "3.0"))
    except ValueError:
        watch_interval = 3.0

    try:
        dashboard_port = int(os.getenv("DASHBOARD_PORT", "8765"))
    except ValueError:
        dashboard_port = 8765

    settings = Settings(
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_allowed_user_ids=_parse_user_ids(os.getenv("TELEGRAM_ALLOWED_USER_IDS")),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash",
        mektep_url=os.getenv("MEKTEP_URL", "https://mektep.edu.kz/").strip() or "https://mektep.edu.kz/",
        mektep_profile=os.getenv("MEKTEP_PROFILE", "mektep").strip() or "mektep",
        dry_run=_parse_bool(os.getenv("DRY_RUN"), default=False),
        auto_save=_parse_bool(os.getenv("AUTO_SAVE"), default=False),
        match_threshold=max(0.4, min(0.99, match_threshold)),
        watch_interval_seconds=max(1.0, min(60.0, watch_interval)),
        dashboard_host=os.getenv("DASHBOARD_HOST", "127.0.0.1").strip() or "127.0.0.1",
        dashboard_port=dashboard_port,
        data_dir=data_dir,
    )
    settings.ensure_dirs()
    return settings
