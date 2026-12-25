"""Console and rotating-file logging, with session tokens removed."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_TOKEN = re.compile(r"(jsessionid=)[^\s?&#;\"']+", re.IGNORECASE)


def redact(text: str) -> str:
    return _TOKEN.sub(r"\1[removed]", text)


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(data_dir: Path) -> logging.Logger:
    data_dir.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("mcq")
    log.setLevel(logging.INFO)
    if not log.handlers:
        file = RotatingFileHandler(
            data_dir / "companion.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        for handler in (logging.StreamHandler(), file):
            handler.setFormatter(
                _RedactingFormatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
            )
            log.addHandler(handler)
    return log
