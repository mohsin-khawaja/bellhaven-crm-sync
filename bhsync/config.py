"""Runtime configuration, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SITE = "https://analyst-assessment-production.up.railway.app"
PARENT_ACCOUNT_NAME = "Bellhaven Senior Living (Parent Account)"


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Config:
    site_url: str
    api_url: str
    api_token: str
    db_path: str
    parent_account_name: str
    parent_account_id: str  # optional override; resolved by name when empty
    # Safety valve for daily runs: if the scrape returns far fewer locations than the
    # last good run, abort instead of proposing "not on website" for half the portfolio.
    min_scrape_ratio: float

    @property
    def crm_browser_url(self) -> str:
        return f"{self.site_url}/crm/{self.api_token}/accounts"


def load_config(require_token: bool = True) -> Config:
    _load_dotenv(Path.cwd() / ".env")
    site = os.environ.get("BELLHAVEN_SITE_URL", DEFAULT_SITE).rstrip("/")
    token = os.environ.get("BELLHAVEN_API_TOKEN", "")
    if require_token and not token:
        raise SystemExit("BELLHAVEN_API_TOKEN is not set (copy .env.example to .env and fill it in)")
    return Config(
        site_url=site,
        api_url=os.environ.get("BELLHAVEN_API_URL", f"{site}/api/v1").rstrip("/"),
        api_token=token,
        db_path=os.environ.get("BHSYNC_DB", "data/bhsync.db"),
        parent_account_name=os.environ.get("BELLHAVEN_PARENT_NAME", PARENT_ACCOUNT_NAME),
        parent_account_id=os.environ.get("BELLHAVEN_PARENT_ID", ""),
        min_scrape_ratio=float(os.environ.get("BHSYNC_MIN_SCRAPE_RATIO", "0.8")),
    )
