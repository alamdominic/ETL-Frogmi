"""ETL Frogmi — Orchestrator exclusivo para store_beat_events.

Usage:
    python orchestrator_events.py DD/MM/YYYY                   # desde fecha hasta hoy
    python orchestrator_events.py DD/MM/YYYY DD/MM/YYYY        # rango explícito
"""

import logging
import sys
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from log_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

from data_access.engine import build_engine
from date_utils import parse_date, validate_period
from extract.frogmi_client import build_url, fetch_all
from extract.raw_storage import save
from load.loader import load_events
from transform.transformer import transform_events


def run(date_from: str, date_to: str | None = None) -> None:
    """Execute the complete ETL pipeline exclusively for ``store_beat_events``.

    This orchestrator is a focused alternative to ``orchestrator.py`` for when
    only event data needs to be refreshed — useful for backfills or testing
    without touching stores/users/results.

    Steps performed in order:
    1. Validate the date range (``date_from`` must not be future or after ``date_to``).
    2. Convert dates to ISO 8601 format required by the Frogmi API.
    3. Generate a unique ``execution_id`` (UUID) to identify this run.
    4. **Extract** — fetch all pages from ``/api/v3/store_beat/events``.
    5. **Save raw** — write pages to ``raw_data/events/<today>/<execution_id>.json``.
    6. **Transform** — normalize raw JSON into a pandas DataFrame.
    7. **Load** — upsert rows into ``frogmi.store_beat_events`` in PostgreSQL.
    8. Dispose the database engine (always runs, even if an error occurred).

    Args:
        date_from: Start of the extraction period in ``DD/MM/YYYY`` format
                   (e.g. ``'01/06/2026'``).  Must not be a future date.
        date_to:   End of the extraction period in ``DD/MM/YYYY`` format.
                   If omitted, today's date is used as the end of the period.

    Raises:
        SystemExit: If ``date_from`` is in the future or after ``date_to``.

    Example:
        >>> run("01/06/2026")                  # from June 1 to today
        >>> run("01/06/2026", "15/06/2026")    # explicit range
    """
    raw_to = date_to or date.today().strftime("%d/%m/%Y")

    dt_from = parse_date(date_from)
    dt_to = parse_date(raw_to)
    validate_period(dt_from, dt_to, date_from, raw_to)

    iso_from = dt_from.strftime("%Y-%m-%dT%H:%M:%S-04:00")
    iso_to = dt_to.strftime("%Y-%m-%dT%H:%M:%S-04:00")

    execution_id = str(uuid.uuid4())
    extraction_date = date.today().isoformat()
    engine = build_engine()

    logger.info(
        "ETL events start | execution_id=%s | period=%s -> %s",
        execution_id,
        date_from,
        raw_to,
    )

    try:
        pages = fetch_all(build_url("events", iso_from, iso_to))
        save("events", pages, execution_id)
        count = sum(len(p.get("data", [])) for p in pages)
        df = transform_events(execution_id, extraction_date)
        loaded = load_events(df, engine, execution_id)
        logger.info("events | extracted=%d | loaded=%d", count, loaded)
        print(
            f"ETL done | events | extracted={count} | loaded={loaded} ----------------------"
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    args = sys.argv[1:]

    if args:
        date_from_arg = args[0]
        date_to_arg = args[1] if len(args) > 1 else None
        run(date_from_arg, date_to_arg)
    else:
        run("01/03/2026", "01/04/2026")
