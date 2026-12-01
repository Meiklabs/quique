"""Application logging.

The desktop app runs under ``pythonw.exe``, where ``stderr`` does not exist, so
every warning logged during a meeting (a dead loopback channel, a dropped audio
block, a failed summary) used to disappear. A rotating file keeps that history
available after the fact.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

LOG_FILE_NAME = "transcriptor.log"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
MAX_LOG_BYTES = 2_000_000
LOG_BACKUP_COUNT = 3

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def log_directory() -> Path:
    """Return the directory that holds the log files.

    The project ``logs`` folder keeps the file next to the app the user already
    opens; ``%LOCALAPPDATA%`` is the fallback for read-only installations.
    """

    override = os.getenv("MEIK_LOG_DIR")
    if override:
        return Path(override).expanduser()
    project_logs = PROJECT_ROOT / "logs"
    if project_logs.is_dir() or os.access(PROJECT_ROOT, os.W_OK):
        return project_logs
    local_appdata = os.getenv("LOCALAPPDATA")
    if local_appdata:
        return Path(local_appdata) / "MeikLabs" / "Transcriptor" / "logs"
    return Path.home() / ".meiklabs" / "transcriptor" / "logs"


class _ResilientRotatingFileHandler(RotatingFileHandler):
    """Recreate the log folder and never let logging break the app.

    The directory can disappear while the app runs (temp cleanup, a moved
    project folder); a logging call must not raise in that case.
    """

    def _open(self) -> Any:
        try:
            Path(self.baseFilename).parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return super()._open()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            super().emit(record)
        except (OSError, ValueError):  # pragma: no cover - disk/encoding failures
            pass


def configure_logging(level: int = logging.INFO) -> Path | None:
    """Attach a rotating file handler and log uncaught errors.

    Returns the log file path, or ``None`` when the file cannot be created: the
    app must keep working, with console logging only, in that case.
    """

    handlers: list[logging.Handler] = []
    log_path: Path | None = None
    try:
        directory = log_directory()
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / LOG_FILE_NAME
        handlers.append(
            _ResilientRotatingFileHandler(
                log_path,
                maxBytes=MAX_LOG_BYTES,
                backupCount=LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
        )
    except (OSError, ValueError):
        log_path = None
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))

    logging.basicConfig(level=level, format=LOG_FORMAT, handlers=handlers, force=True)
    _install_exception_hooks()
    logging.getLogger(__name__).info("Logging to %s", log_path or "console only")
    return log_path


def _install_exception_hooks() -> None:
    """Log uncaught errors from the main thread and from worker threads."""

    def log_uncaught(exc_type, exc_value, exc_traceback) -> None:
        logging.getLogger("transcriptor").critical(
            "Uncaught exception", exc_info=(exc_type, exc_value, exc_traceback)
        )

    def log_uncaught_thread(args) -> None:
        thread_name = args.thread.name if args.thread is not None else "?"
        logging.getLogger("transcriptor").critical(
            "Uncaught exception in thread %s",
            thread_name,
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = log_uncaught
    threading.excepthook = log_uncaught_thread
