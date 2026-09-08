"""Configuration, read once at import."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).parent

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))

COMPETITORS_FILE = Path(os.environ.get("COMPETITORS_FILE", ROOT / "competitors.txt"))
ALERT_WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL") or None
CUSTOMER_LEGS = tuple(
    leg.strip() for leg in os.environ.get("CUSTOMER_LEGS", "a").split(",") if leg.strip()
)


def load_competitors(path=None):
    """Read competitor names, ignoring blanks and comments."""
    path = Path(path) if path else COMPETITORS_FILE
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        names.append(line)
    return names
