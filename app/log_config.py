"""Configuración centralizada de logging para ETL Frogmi.

Escribe a stdout Y a logs/etl_frogmi.log (rotación diaria, últimos 30 días).
"""

import logging
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

_LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
_LOG_FILE = _LOG_DIR / "etl_frogmi.log"
_FMT = "%(asctime)s  %(levelname)-8s  %(name)s — %(message)s"

_configured = False


def setup_logging(level: int = logging.INFO) -> None:
    """Configure the root logger to write to both the console and a rotating log file.

    Sets up two handlers on the root logger:
    - **Console (stdout)**: All log messages at or above ``level`` are printed
      to standard output.  Useful for monitoring a run in the terminal.
    - **File (rotating)**: Messages are appended to ``logs/etl_frogmi.log``.
      The file rotates at midnight every day, and the last 30 rotated files are
      kept before older ones are deleted.

    This function is idempotent: calling it more than once (e.g. from two
    modules that both call it at import time) has no effect after the first call,
    preventing duplicate log entries.

    The ``logs/`` directory is created automatically if it does not exist.

    Log format::

        2026-06-22 12:34:56,789  INFO      app.orchestrator — ETL start | execution_id=...

    Args:
        level: Minimum logging level to capture.  Defaults to ``logging.INFO``.
               Pass ``logging.DEBUG`` to see detailed per-page fetch logs.
    """
    global _configured
    if _configured:
        return

    _LOG_DIR.mkdir(exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level)

    formatter = logging.Formatter(_FMT)

    # — consola ──────────────────────────────────────────────────────────
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)

    # — archivo (rotación diaria, 30 días) ───────────────────────────────
    file_handler = TimedRotatingFileHandler(
        _LOG_FILE,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    _configured = True
