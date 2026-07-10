"""Write one audit row per endpoint per ETL run into etl_execution_aws.etl_frogmi.

status values:
    'success' — items found, transform+load completed normally.
    'empty'   — API returned 0 items for the requested period; processing
                skipped intentionally.  Valid business outcome, not an error.
    'error'   — an exception interrupted the pipeline for this endpoint.
"""

import logging
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)

ETL_TRACKING_TABLE = "etl_execution_aws.etl_frogmi"
ETL_VERSION = "1.0.0"

_INSERT = text(f"""
    INSERT INTO {ETL_TRACKING_TABLE}
        (execution_id, etl_version, execution_type, source_file,
         start_time, end_time, duration_seconds,
         records_extracted, records_loaded, records_rejected,
         status, error_message, error_stacktrace, request_id)
    VALUES
        (:execution_id, :etl_version, :execution_type, :source_file,
         :start_time, :end_time, :duration_seconds,
         :records_extracted, :records_loaded, :records_rejected,
         :status, :error_message, :error_stacktrace, :request_id)
""")


def record_execution(
    engine: Engine | None,
    execution_id: str,
    endpoint: str,
    status: str,
    start_time: datetime,
    end_time: datetime,
    records_extracted: int = 0,
    records_loaded: int = 0,
    records_rejected: int = 0,
    source_file: Path | None = None,
    error_message: str | None = None,
    error_stacktrace: str | None = None,
    request_id: str | None = None,
) -> None:
    """Insert one audit row into etl_execution_aws.etl_frogmi.

    This function never raises — auditing is a side effect and must never
    take down the main pipeline. Any failure is logged and swallowed.

    Args:
        engine:             Active SQLAlchemy Engine, or None if unavailable.
        execution_id:       Run identifier (UUID string) shared by every
                             endpoint of the same orchestrator run.
        endpoint:           One of 'stores', 'users', 'events', 'results'.
        status:             'success', 'empty', or 'error'.
        start_time:         UTC datetime when pipeline for this endpoint started.
        end_time:           UTC datetime when pipeline for this endpoint finished.
        records_extracted:  Items returned by the API.
        records_loaded:     Rows sent to the load step (inserted + skipped duplicates).
        records_rejected:   Rows discarded (transform errors, type coercion failures).
        source_file:        Path to the raw JSON file saved by raw_storage.save().
        error_message:      Exception text or descriptive note (empty/error cases).
        error_stacktrace:   Full traceback text, only present on 'error'.
        request_id:         Optional invocation id (e.g. Lambda request id).
    """
    if engine is None:
        logger.warning("execution_tracker | no engine available, skipping audit insert")
        return

    duration_seconds = int((end_time - start_time).total_seconds())

    try:
        with engine.begin() as conn:
            conn.execute(
                _INSERT,
                {
                    "execution_id": f"{execution_id}_{endpoint}",
                    "etl_version": ETL_VERSION,
                    "execution_type": endpoint,
                    "source_file": str(source_file) if source_file else None,
                    "start_time": start_time,
                    "end_time": end_time,
                    "duration_seconds": duration_seconds,
                    "records_extracted": records_extracted,
                    "records_loaded": records_loaded,
                    "records_rejected": records_rejected,
                    "status": status,
                    "error_message": error_message,
                    "error_stacktrace": error_stacktrace,
                    "request_id": request_id,
                },
            )
        logger.info(
            "execution_tracker | endpoint=%s | status=%s | extracted=%d | loaded=%d",
            endpoint,
            status,
            records_extracted,
            records_loaded,
        )
    except Exception as e:
        logger.error("execution_tracker | failed to record audit row: %s", e)
