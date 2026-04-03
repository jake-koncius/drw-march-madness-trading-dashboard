"""
Application configuration: paths and DRW credentials from environment.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent


def _load_environment() -> None:
    """Load variables from ``.env`` in the project root into ``os.environ``."""
    load_dotenv(PROJECT_ROOT / ".env")


_load_environment()

TOKEN = os.getenv("TOKEN", "").strip()
GAME_ID = int(os.getenv("GAME_ID", "160") or "160")
BASE_URL = os.getenv("BASE_URL", "https://games.drw.com").strip().rstrip("/")

if not TOKEN:
    raise RuntimeError(
        "TOKEN is not set. Copy .env.example to .env and set TOKEN, GAME_ID, and BASE_URL."
    )

DATA_PATH = PROJECT_ROOT / "ev_output.csv"
LIVE_PRICES_PATH = PROJECT_ROOT / "live_prices.json"

# Map dashboard / model team names to DRW API display_symbol values
REVERSE_NAME_MAP: dict[str, str] = {
    "LIU Brooklyn": "Long Island",
    "Queens NC": "Queens",
    "Connecticut": "UConn",
    "McNeese St": "McNeese",
    "Prairie View A&M": "Prairie View",
    "N Dakota St": "North Dakota St",
    "St Louis": "Saint Louis",
    "Kennesaw": "Kennesaw St",
    "St John's": "St Johns",
    "St Mary's CA": "Saint Marys",
}

FORWARD_NAME_MAP: dict[str, str] = {v: k for k, v in REVERSE_NAME_MAP.items()}
