"""ETL Frogmi — Orchestrator.

Responsabilidad única: recibir argumentos CLI, construir el contexto de ejecución
(execution_id, fechas, engine) y delegar a los mini-orquestadores de cada endpoint.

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
import traceback
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from log_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

from data_access.engine import build_engine
from data_access.execution_tracker import record_execution
from date_utils import parse_date, today, validate_period
from notify.email_notifier import send_failure_email
from pipelines.events import run_events
from pipelines.results import run_results
from pipelines.stores import run_stores
from pipelines.users import run_users

VALID_ENDPOINTS = {"stores", "users", "results", "events"}


def _handle_failure(
    exc: Exception,
    engine,
    execution_id: str,
    endpoint: str,
    start_time: datetime,
) -> None:
    """Log, record DB audit row, and send failure email for a pipeline exception.

    Each step is isolated in its own try/except so a broken SMTP config or a
    DB write failure never suppresses the original exception.
    """
    end_time = datetime.now(timezone.utc)
    logger.error("%s | pipeline error: %s", endpoint, exc, exc_info=True)
    try:
        record_execution(
            engine,
            execution_id,
            endpoint,
            status="error",
            start_time=start_time,
            end_time=end_time,
            error_message=str(exc),
            error_stacktrace=traceback.format_exc(),
        )
    except Exception as db_exc:
        logger.error("_handle_failure | DB record failed: %s", db_exc)
    try:
        send_failure_email(exc, execution_id, endpoint, start_time, end_time)
    except Exception as email_exc:
        logger.error("_handle_failure | email delivery failed: %s", email_exc)


def run(
    date_from: str, date_to: str | None = None, endpoint: str | None = None
) -> None:
    """Main entry point for the ETL pipeline.

    Validates dates, creates execution_id, opens DB engine, and dispatches to the
    endpoint pipeline(s).  Engine is always disposed in the ``finally`` block.

    Args:
        date_from: Period start in ``DD/MM/YYYY`` format. Must not be future.
        date_to:   Period end in ``DD/MM/YYYY`` format. Defaults to today.
        endpoint:  One of ``'stores'``, ``'users'``, ``'results'``, ``'events'``.
                   ``None`` runs all four in order.

    Raises:
        SystemExit: On invalid date range (via ``validate_period``).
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
            _start = datetime.now(timezone.utc)
            try:
                run_stores(execution_id, extraction_date, engine)
                print("ETL done | stores only ----------------------")
            except Exception as exc:
                _handle_failure(exc, engine, execution_id, "stores", _start)
                raise

        elif endpoint == "users":
            _start = datetime.now(timezone.utc)
            try:
                run_users(execution_id, extraction_date, engine)
                print("ETL done | users only ----------------------")
            except Exception as exc:
                _handle_failure(exc, engine, execution_id, "users", _start)
                raise

        elif endpoint == "results":
            _start = datetime.now(timezone.utc)
            try:
                run_results(execution_id, extraction_date, iso_from, iso_to, engine)
                print("ETL done | results only ----------------------")
            except Exception as exc:
                _handle_failure(exc, engine, execution_id, "results", _start)
                raise

        elif endpoint == "events":
            _start = datetime.now(timezone.utc)
            try:
                run_events(execution_id, extraction_date, iso_from, iso_to, engine)
                print("ETL done | events only ----------------------")
            except Exception as exc:
                _handle_failure(exc, engine, execution_id, "events", _start)
                raise

        else:
            # Run all — continue past individual failures so one bad endpoint
            # does not block the remaining ones.
            _all = [
                ("stores", run_stores, (execution_id, extraction_date, engine)),
                ("users", run_users, (execution_id, extraction_date, engine)),
                (
                    "events",
                    run_events,
                    (execution_id, extraction_date, iso_from, iso_to, engine),
                ),
                (
                    "results",
                    run_results,
                    (execution_id, extraction_date, iso_from, iso_to, engine),
                ),
            ]
            failures: list[str] = []
            for ep_name, ep_fn, ep_args in _all:
                _start = datetime.now(timezone.utc)
                try:
                    ep_fn(*ep_args)
                except Exception as exc:
                    _handle_failure(exc, engine, execution_id, ep_name, _start)
                    failures.append(ep_name)

            if failures:
                print(
                    f"ETL done | failures in: {', '.join(failures)} ----------------------"
                )
            else:
                print("ETL done | all endpoints ----------------------")

    finally:
        engine.dispose()


if __name__ == "__main__":
    # Manual backfill entrypoint — NOT used by the scheduled Lambda path
    # (lambda_handler.py calls run() directly with yesterday/today).
    # Corre en bloques de 5 días desde `start` hasta hoy.
    # `start` is a one-off maintenance date — update it before reusing this block.
    start = datetime(2026, 5, 1)
    end_limit = datetime.combine(date.today(), datetime.min.time())
    step = timedelta(days=5)

    current = start
    while current <= end_limit:
        chunk_to = min(current + step - timedelta(days=1), end_limit)
        run(current.strftime("%d/%m/%Y"), chunk_to.strftime("%d/%m/%Y"))
        current = chunk_to + timedelta(days=1)
