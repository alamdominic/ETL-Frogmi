"""Mini-orchestrator for the users endpoint.

Responsabilidad única: Extract → Save raw → Transform → Load para /api/v3/users.
No date filter — descarga el directorio completo de usuarios en cada ejecución.
"""

import logging
from datetime import datetime, timezone

from data_access.execution_tracker import record_execution
from extract.frogmi_client import build_url, fetch_all
from extract.raw_storage import save
from load.loader import load_users
from transform.transformer import transform_users

logger = logging.getLogger(__name__)


def run_users(execution_id: str, extraction_date: str, engine) -> int:
    """Execute the full ETL pipeline for the ``users`` endpoint.

    Steps:
    1. Extract — download all pages from ``/api/v3/users``.
    2. Save raw — persist JSON to ``raw_data/users/<today>/<execution_id>.json``.
    3. Transform — normalize into a DataFrame (id, name, last_name, email, active, role).
    4. Load — upsert into ``frogmi.users`` (INSERT … ON CONFLICT DO NOTHING).

    Args:
        execution_id:    Unique run identifier (UUID string).
        extraction_date: Extraction date written to every row (``YYYY-MM-DD``).
        engine:          Active SQLAlchemy Engine.

    Returns:
        Number of rows sent to the load step (inserted + skipped duplicates).
    """
    start_time = datetime.now(timezone.utc)
    pages = fetch_all(build_url("users"))
    raw_path = save("users", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)

    if count == 0:
        logger.info("users | API returned 0 items — skipping transform/load")
        record_execution(
            engine, execution_id, "users",
            status="empty",
            start_time=start_time,
            end_time=datetime.now(timezone.utc),
            records_extracted=0, records_loaded=0,
            source_file=raw_path,
            error_message="API returned 0 items",
        )
        return 0

    df = transform_users(execution_id, extraction_date)
    loaded = load_users(df, engine, execution_id)
    record_execution(
        engine, execution_id, "users",
        status="success",
        start_time=start_time,
        end_time=datetime.now(timezone.utc),
        records_extracted=count, records_loaded=loaded,
        source_file=raw_path,
    )
    logger.info("users | extracted=%d | loaded=%d", count, loaded)
    return loaded
