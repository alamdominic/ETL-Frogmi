"""Configuración centralizada de logging para ETL Frogmi.

- AWS Lambda : stdout únicamente → CloudWatch Logs.
- Local      : stdout + archivo rotativo en logs/etl_frogmi.log.

Detección de entorno: presencia de AWS_LAMBDA_FUNCTION_NAME.
"""

import logging
import os
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

_FMT = "%(asctime)s  %(levelname)-8s  %(name)s — %(message)s"
_configured = False


def _is_lambda() -> bool:
    return os.environ.get("AWS_LAMBDA_FUNCTION_NAME") is not None


def _local_log_dir() -> Path:
    """Directorio de logs para ejecución local (relativo al repo)."""
    return Path(__file__).resolve().parent.parent / "logs"


def setup_logging(level: int = logging.INFO) -> None:
    """Configure root logger según entorno de ejecución.

    Lambda  → StreamHandler(stdout) únicamente. CloudWatch captura stdout
              automáticamente; no se escribe nada en disco.
    Local   → StreamHandler(stdout) + TimedRotatingFileHandler en logs/.

    Idempotente: llamadas posteriores no tienen efecto.

    Args:
        level: Nivel mínimo de logging. Default: logging.INFO.
    """
    global _configured
    if _configured:
        return

    root = logging.getLogger()
    root.setLevel(level)

    formatter = logging.Formatter(_FMT)

    # — stdout (siempre activo) ──────────────────────────────────────────────
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)

    # — archivo rotativo (solo local) ────────────────────────────────────────
    if not _is_lambda():
        log_dir = _local_log_dir()
        log_dir.mkdir(exist_ok=True)
        file_handler = TimedRotatingFileHandler(
            log_dir / "etl_frogmi.log",
            when="midnight",
            interval=1,
            backupCount=30,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    _configured = True