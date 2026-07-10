"""Date parsing and period validation utilities for ETL CLI input."""

import sys
import time
from datetime import date, datetime, timedelta


def today() -> str:
    """Return today's date as a ``DD/MM/YYYY`` string for use as ETL run argument.

    Uses the ``time`` module so the value always reflects the wall-clock date
    at the moment the container/process starts.  Intended as the default
    ``date_from`` when the orchestrator is launched without explicit CLI args
    (e.g. by Lambda or a scheduled Docker container).

    Returns:
        Today's date formatted as ``'DD/MM/YYYY'`` (e.g. ``'22/06/2026'``).

    Example:
        >>> today()
        '22/06/2026'
    """
    return time.strftime("%d/%m/%Y")


def yesterday() -> str:
    """Return yesterday's date as a ``DD/MM/YYYY`` string.

    Used as the default ``date_from`` for daily scheduled runs, so each run
    covers the previous full day (``events``/``results`` period filters need a
    non-zero window — ``date_from == date_to`` would query a zero-second range).

    Returns:
        Yesterday's date formatted as ``'DD/MM/YYYY'``.
    """
    return (date.today() - timedelta(days=1)).strftime("%d/%m/%Y")


def parse_date(value: str) -> datetime:
    """Convert a date string entered by the user into a Python ``datetime`` object.

    Accepts two common date formats to be lenient with CLI input:
    - ``DD/MM/YYYY`` — e.g. ``'22/06/2026'``
    - ``DD-MM-YYYY`` — e.g. ``'22-06-2026'``

    Args:
        value: Date string provided by the user on the command line.

    Returns:
        ``datetime`` object at midnight (00:00:00) on the given date.

    Raises:
        ValueError: If ``value`` does not match either accepted format.
                    The error message tells the user which format to use.

    Example:
        >>> parse_date("22/06/2026")
        datetime.datetime(2026, 6, 22, 0, 0)
    """
    for fmt in ("%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise ValueError(f"Fecha inválida '{value}'. Usar formato DD/MM/YYYY")


def validate_period(dt_from: datetime, dt_to: datetime, raw_from: str, raw_to: str) -> None:
    """Validate that the requested date range is logically coherent.

    Enforces two rules:
    1. ``date_from`` must not be in the future — the API cannot return data for
       dates that haven't happened yet.
    2. ``date_from`` must be on or before ``date_to`` — a period where the start
       is after the end makes no sense.

    If either rule is violated, an error message is printed to the console and
    the program exits with code 1.  The ``raw_from``/``raw_to`` strings are
    included in the message so the user sees their original input.

    Args:
        dt_from:  Parsed start datetime (from ``parse_date(date_from)``).
        dt_to:    Parsed end datetime (from ``parse_date(date_to)``).
        raw_from: Original start date string typed by the user (for error messages).
        raw_to:   Original end date string typed by the user (for error messages).

    Returns:
        None if validation passes.

    Raises:
        SystemExit(1): If ``dt_from`` is future, or if ``dt_from > dt_to``.
    """
    today = datetime.combine(date.today(), datetime.min.time())

    if dt_from > today:
        print(f"Error: fecha de inicio '{raw_from}' es futura (hoy es {date.today().strftime('%d/%m/%Y')})")
        sys.exit(1)

    if dt_from > dt_to:
        print(f"Error: fecha de inicio '{raw_from}' es posterior a fecha de fin '{raw_to}'")
        sys.exit(1)