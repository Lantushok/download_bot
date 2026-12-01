"""Settings read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _read_secret(value_var: str, file_var: str) -> str:
    """Read a secret from VAR, or from the file named in VAR_FILE."""
    value = os.environ.get(value_var, "").strip()
    if value:
        return value
    path = os.environ.get(file_var, "").strip()
    if path:
        return Path(path).expanduser().read_text().strip()
    return ""


def _ids(raw: str) -> set[int]:
    return {int(x) for x in raw.replace(",", " ").split() if x.strip()}


@dataclass(frozen=True)
class Config:
    telegram_token: str
    allowed_user_ids: set[int] = field(default_factory=set)

    prowlarr_url: str = "http://localhost:9696"
    prowlarr_api_key: str = ""

    transmission_host: str = "localhost"
    transmission_port: int = 9091
    transmission_user: str = ""
    transmission_password: str = ""

    movies_dir: str = "/mnt/ssd/plex/films"
    tv_dir: str = "/mnt/ssd/plex/tv-shows"

    plex_url: str = "http://localhost:32400"
    plex_token: str = ""

    state_file: str = "state.json"
    results_per_page: int = 8
    check_interval_sec: int = 60

    @classmethod
    def from_env(cls) -> "Config":
        token = _read_secret("TELEGRAM_TOKEN", "TELEGRAM_TOKEN_FILE")
        if not token:
            raise SystemExit("TELEGRAM_TOKEN is not set")
        api_key = _read_secret("PROWLARR_API_KEY", "PROWLARR_API_KEY_FILE")
        if not api_key:
            raise SystemExit("PROWLARR_API_KEY (or PROWLARR_API_KEY_FILE) is not set")
        env = os.environ.get
        return cls(
            telegram_token=token,
            allowed_user_ids=_ids(env("ALLOWED_USER_IDS", "")),
            prowlarr_url=env("PROWLARR_URL", cls.prowlarr_url).rstrip("/"),
            prowlarr_api_key=api_key,
            transmission_host=env("TRANSMISSION_HOST", cls.transmission_host),
            transmission_port=int(env("TRANSMISSION_PORT", cls.transmission_port)),
            transmission_user=env("TRANSMISSION_USER", ""),
            transmission_password=_read_secret(
                "TRANSMISSION_PASSWORD", "TRANSMISSION_PASSWORD_FILE"
            ),
            movies_dir=env("MOVIES_DIR", cls.movies_dir),
            tv_dir=env("TV_DIR", cls.tv_dir),
            plex_url=env("PLEX_URL", cls.plex_url).rstrip("/"),
            plex_token=_read_secret("PLEX_TOKEN", "PLEX_TOKEN_FILE"),
            state_file=env("STATE_FILE", cls.state_file),
            results_per_page=int(env("RESULTS_PER_PAGE", cls.results_per_page)),
            check_interval_sec=int(env("CHECK_INTERVAL_SEC", cls.check_interval_sec)),
        )
