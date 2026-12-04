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
# The sidecar only listens. The call itself is a bridge: whoever dials the
# number is connected to TO_NUMBER, from FROM_NUMBER, and the sidecar hears
# both legs. Leave TO_NUMBER unset and the call is answered and hung up, which
# is only useful for checking that the platform can fetch the document.
FROM_NUMBER = os.environ.get("FROM_NUMBER", "").strip()
TO_NUMBER = os.environ.get("TO_NUMBER", "").strip()
# The number visitors dial, shown on the landing page. Display only: the
# number's call handler is configured in the space, not here.
DEMO_NUMBER = os.environ.get("DEMO_NUMBER", "").strip()
# The model both AIs run on: the sidecar listener (ai_sidecar "model") and
# Sam (the ai verb's params.ai_model). Unset uses the platform default.
AI_MODEL = os.environ.get("AI_MODEL", "").strip()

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
