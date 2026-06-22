"""ETL Frogmi — Orchestrator (Extract → Transform → Load).

Usage:
    python orchestrator.py DD/MM/YYYY                          # todos los endpoints
    python orchestrator.py DD/MM/YYYY DD/MM/YYYY               # rango explícito
    python orchestrator.py DD/MM/YYYY --endpoint stores        # solo stores
    python orchestrator.py DD/MM/YYYY --endpoint users         # solo users
    python orchestrator.py DD/MM/YYYY --endpoint results       # solo results
    python orchestrator.py DD/MM/YYYY --endpoint events        # solo events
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
from load.loader import load_events, load_results, load_stores, load_users
from transform.transformer import (
    transform_events,
    transform_results,
    transform_stores,
    transform_users,
)

VALID_ENDPOINTS = {"stores", "users", "results", "events"}


def run_events(
    execution_id: str, extraction_date: str, iso_from: str, iso_to: str, engine
) -> int:
    """Execute the full ETL pipeline for the ``store_beat_events`` endpoint.

    Steps performed in order:
    1. **Extract** — download all pages from the ``/api/v3/store_beat/events``
       endpoint for the specified date range.
    2. **Save raw** — persist the raw JSON pages to
       ``raw_data/events/<today>/<execution_id>.json``.
    3. **Transform** — convert raw JSON into a normalized pandas DataFrame.
    4. **Load** — upsert the DataFrame into ``frogmi.store_beat_events`` in
       PostgreSQL (INSERT … ON CONFLICT DO NOTHING).

    Args:
        execution_id:    Unique identifier for this ETL run (UUID string).
                         Used as the raw file name and for traceability in the DB.
        extraction_date: Date when extraction runs (ISO format ``YYYY-MM-DD``).
                         Written to every row in the staging table.
        iso_from:        Period start in ISO 8601 format with timezone offset
                         (e.g. ``'2026-06-01T00:00:00-04:00'``).
        iso_to:          Period end in ISO 8601 format with timezone offset.
        engine:          Active SQLAlchemy ``Engine`` connected to the database.

    Returns:
        Total number of rows sent to the load step (inserted + previously
        existing duplicates that were silently skipped).
    """
    pages = fetch_all(build_url("events", iso_from, iso_to))
    save("events", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)
    df = transform_events(execution_id, extraction_date)
    loaded = load_events(df, engine, execution_id)
    logger.info("events | extracted=%d | loaded=%d", count, loaded)
    return loaded


def run_stores(execution_id: str, extraction_date: str, engine) -> tuple[int, int]:
    """Execute the full ETL pipeline for the ``stores`` endpoint.

    Stores are a catalog (no date filter needed) — every run downloads the
    complete list of stores for the company.

    Steps performed in order:
    1. **Extract** — download all pages from ``/api/v3/stores``.
    2. **Save raw** — persist raw JSON to
       ``raw_data/stores/<today>/<execution_id>.json``.
    3. **Transform** — produce a normalized DataFrame with one row per store
       (id, code, name, coordinates, brand, zone, etc.).
    4. **Load** — upsert into ``frogmi.stores`` in PostgreSQL.

    Args:
        execution_id:    Unique run identifier (UUID string).
        extraction_date: Extraction date written to every row (``YYYY-MM-DD``).
        engine:          Active SQLAlchemy Engine.

    Returns:
        Number of rows sent to the load step.
    """
    pages = fetch_all(build_url("stores"))
    save("stores", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)
    df = transform_stores(execution_id, extraction_date)
    loaded = load_stores(df, engine, execution_id)
    logger.info("stores | extracted=%d | loaded=%d", count, loaded)
    return loaded


def run_users(execution_id: str, extraction_date: str, engine) -> int:
    """Execute the full ETL pipeline for the ``users`` endpoint.

    Users are a catalog (no date filter needed) — every run downloads the
    complete user directory for the company.

    Steps performed in order:
    1. **Extract** — download all pages from ``/api/v3/users``.
    2. **Save raw** — persist raw JSON to
       ``raw_data/users/<today>/<execution_id>.json``.
    3. **Transform** — produce a normalized DataFrame with one row per user
       (id, name, last_name, email, active, role).
    4. **Load** — upsert into ``frogmi.users`` in PostgreSQL.

    Args:
        execution_id:    Unique run identifier (UUID string).
        extraction_date: Extraction date written to every row (``YYYY-MM-DD``).
        engine:          Active SQLAlchemy Engine.

    Returns:
        Number of rows sent to the load step.
    """
    pages = fetch_all(build_url("users"))
    save("users", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)
    df = transform_users(execution_id, extraction_date)
    loaded = load_users(df, engine, execution_id)
    logger.info("users | extracted=%d | loaded=%d", count, loaded)
    return loaded


def run_results(
    execution_id: str, extraction_date: str, iso_from: str, iso_to: str, engine
) -> dict[str, tuple[int, int]]:
    """Execute the full ETL pipeline for the ``store_beat_results`` endpoint.

    Results are answers to questionnaire tasks completed by field agents.
    Each result can have zero or more *alternatives* (for multiple-choice
    questions), so this pipeline loads data into two tables.

    Steps performed in order:
    1. **Extract** — download all pages from ``/api/v3/store_beat/results``
       for the specified date range.
    2. **Save raw** — persist raw JSON to
       ``raw_data/results/<today>/<execution_id>.json``.
    3. **Transform** — produce two DataFrames:
       ``store_beat_results`` (one row per answer) and
       ``result_alternatives`` (one row per selectable option).
    4. **Load** — upsert both DataFrames in FK-safe order
       (results first, then alternatives).

    Args:
        execution_id:    Unique run identifier (UUID string).
        extraction_date: Extraction date written to every row (``YYYY-MM-DD``).
        iso_from:        Period start in ISO 8601 format with timezone offset.
        iso_to:          Period end in ISO 8601 format with timezone offset.
        engine:          Active SQLAlchemy Engine.

    Returns:
        Dictionary with row counts per table::

            {
                "store_beat_results":  <int>,
                "result_alternatives": <int>,
            }
    """
    pages = fetch_all(build_url("results", iso_from, iso_to))
    save("results", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)
    dfs = transform_results(execution_id, extraction_date)
    counts = load_results(dfs, engine, execution_id)
    logger.info(
        "results | extracted=%d | results=%d | alternatives=%d",
        count,
        counts["store_beat_results"],
        counts["result_alternatives"],
    )
    return counts


def run(
    date_from: str, date_to: str | None = None, endpoint: str | None = None
) -> None:
    """Main entry point for the ETL pipeline.

    Validates the requested date range, creates a unique execution ID for this
    run, opens a database connection, and then dispatches to one or more
    endpoint-specific pipeline functions (``run_stores``, ``run_users``,
    ``run_results``, ``run_events``).

    The database engine is always disposed in the ``finally`` block, even if
    an endpoint fails mid-run, so connections are never leaked.

    Args:
        date_from: Start of the extraction period in ``DD/MM/YYYY`` format
                   (e.g. ``'01/06/2026'``).  Must not be a future date.
        date_to:   End of the extraction period in ``DD/MM/YYYY`` format.
                   Defaults to today if not provided.
        endpoint:  Restrict the run to a single endpoint.
                   Accepted values: ``'stores'``, ``'users'``,
                   ``'results'``, ``'events'``.
                   Pass ``None`` (default) to run all four endpoints.

    Raises:
        SystemExit: If ``date_from`` is in the future or if ``date_from`` is
                    after ``date_to`` (validation via ``validate_period``).

    Example:
        >>> run("01/06/2026")                        # all endpoints, today as end date
        >>> run("01/06/2026", "15/06/2026")          # all endpoints, explicit range
        >>> run("01/06/2026", endpoint="events")     # events only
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
        "ETL start | execution_id=%s | period=%s -> %s | endpoint=%s",
        execution_id,
        date_from,
        raw_to,
        endpoint or "all",
    )

    try:
        if endpoint == "stores":
            run_stores(execution_id, extraction_date, engine)
            print("ETL done | stores only ----------------------")
        elif endpoint == "users":
            run_users(execution_id, extraction_date, engine)
            print("ETL done | users only ----------------------")
        elif endpoint == "results":
            run_results(execution_id, extraction_date, iso_from, iso_to, engine)
            print("ETL done | results only ----------------------")
        elif endpoint == "events":
            run_events(execution_id, extraction_date, iso_from, iso_to, engine)
            print("ETL done | events only ----------------------")
        else:
            run_stores(execution_id, extraction_date, engine)
            run_users(execution_id, extraction_date, engine)
            run_events(execution_id, extraction_date, iso_from, iso_to, engine)
            run_results(execution_id, extraction_date, iso_from, iso_to, engine)
            print("ETL done | all endpoints ----------------------")
    finally:
        engine.dispose()


if __name__ == "__main__":
    args = sys.argv[1:]

    endpoint_arg = None
    if "--endpoint" in args:
        idx = args.index("--endpoint")
        endpoint_arg = args[idx + 1]
        args = args[:idx] + args[idx + 2 :]
        if endpoint_arg not in VALID_ENDPOINTS:
            print(
                f"Endpoint inválido: '{endpoint_arg}'. Usa: {', '.join(VALID_ENDPOINTS)}"
            )
            sys.exit(1)

    if args:
        date_from_arg = args[0]
        date_to_arg = args[1] if len(args) > 1 else None
        run(date_from_arg, date_to_arg, endpoint_arg)
    else:
        run("01/04/2026", None, endpoint_arg)
