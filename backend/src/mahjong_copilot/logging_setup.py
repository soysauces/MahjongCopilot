"""Logging configuration with a ring buffer that can stream records to the UI."""

from __future__ import annotations

import collections
import contextlib
import datetime
import logging
import threading
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from .paths import logs_dir

LOGGER_NAME = "mahjong_copilot"
LOGGER = logging.getLogger(LOGGER_NAME)

LOG_FORMAT = "%(asctime)s %(levelname)s [%(threadName)s] %(name)s:%(lineno)d | %(message)s"
_RING_SIZE = 400


def log_formatter() -> logging.Formatter:
    return logging.Formatter(LOG_FORMAT)


class LogRingBuffer(logging.Handler):
    """Keeps the most recent log records and forwards them to subscribers."""

    def __init__(self, maxlen: int = _RING_SIZE) -> None:
        super().__init__(level=logging.DEBUG)
        self.setFormatter(log_formatter())
        self._records: collections.deque[dict[str, Any]] = collections.deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._sinks: list[Callable[[dict[str, Any]], None]] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = {
                "time": datetime.datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
                "timestamp": record.created,
                "level": record.levelname,
                "name": record.name,
                "message": self.format(record),
            }
            with self._lock:
                self._records.append(entry)
                sinks = list(self._sinks)
            for sink in sinks:
                with contextlib.suppress(Exception):  # a broken sink must never break logging
                    sink(entry)
        except Exception:  # pragma: no cover
            self.handleError(record)

    def snapshot(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._records)[-limit:]

    def add_sink(self, sink: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        with self._lock:
            self._sinks.append(sink)

        def remove() -> None:
            with self._lock:
                if sink in self._sinks:
                    self._sinks.remove(sink)

        return remove


_ring = LogRingBuffer()
_initialized = False
log_file_path: Path | None = None


def setup_logging(console: bool = True, file: bool = True) -> LogRingBuffer:
    """Configure the application logger. Safe to call multiple times."""
    global _initialized, log_file_path
    if _initialized:
        return _ring
    logger = LOGGER
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    formatter = log_formatter()

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
    if file:
        log_file_path = logs_dir() / f"app_{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}.log"
        file_handler = RotatingFileHandler(
            log_file_path, maxBytes=4 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    logger.addHandler(_ring)
    _initialized = True
    return _ring


def log_ring() -> LogRingBuffer:
    return _ring
