"""Application log: data/logs/industrial_ai.log (five files of 2 MB), plus the latest problems in memory for the Settings page."""
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler

from backend.core.config import LOG_DIR, LOG_LEVEL

LOG_FILE = LOG_DIR / "industrial_ai.log"
recent: deque[dict] = deque(maxlen=30)
CONTROL = {i: f"\\x{i:02x}" for i in (*range(32), 127)}


class _Lines(logging.Formatter):
    """Every message stays on one line, so text that came from outside cannot imitate an entry. Tracebacks keep their lines."""
    def formatMessage(self, record: logging.LogRecord) -> str:
        record.message = record.message.translate(CONTROL)
        return super().formatMessage(record)


class _Recent(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        text = record.getMessage()
        if record.exc_info and record.exc_info[1]:
            text += f": {type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
        recent.appendleft({"time": datetime.fromtimestamp(record.created), "level": record.levelname.lower(), "source": record.name, "message": text[:400]})


def setup_logging() -> None:
    app = logging.getLogger("industrial_ai")
    if app.handlers:
        return
    app.setLevel(LOG_LEVEL if LOG_LEVEL in logging.getLevelNamesMapping() else "INFO")
    app.propagate = False
    file = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=4, encoding="utf-8", delay=True)
    file.setFormatter(_Lines("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    console, memory = logging.StreamHandler(), _Recent()
    console.setFormatter(_Lines("%(levelname)s: %(message)s"))
    for handler in (console, memory):
        handler.setLevel(logging.WARNING)
    for name in ("industrial_ai", "uvicorn.error", "asyncio"):  # the web server's own errors belong in the same file
        for handler in (file, memory) if name == "uvicorn.error" else (file, console, memory):
            logging.getLogger(name).addHandler(handler)
