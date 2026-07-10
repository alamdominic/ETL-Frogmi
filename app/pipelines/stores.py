"""Mini-orchestrator for the stores endpoint.

Responsabilidad única: Extract → Save raw → Transform → Load para /api/v3/stores.
No date filter — descarga el catálogo completo en cada ejecución.
"""

import logging
from datetime import datetime, timezone

from data_access.execution_tracker import record_execution
from extract.frogmi_client import build_url, fetch_all
from extract.raw_storage import save
from load.loader import load_stores
from transform.transformer import transform_stores

logger = logging.getLogger(__name__)


def run_stores(execution_id: str, extraction_date: str, engine) -> int:
    """Execute the full ETL pipeline for the ``stores`` endpoint.

    Steps:
    1. Extract — download all pages from ``/api/v3/stores``.
    2. Save raw — persist JSON to ``raw_data/stores/<today>/<execution_id>.json``.
    3. Transform — normalize into a DataFrame (id, code, name, coordinates, brand, zone).
    4. Load — upsert into ``frogmi.stores`` (INSERT … ON CONFLICT DO NOTHING).

    Args:
        execution_id:    Unique run identifier (UUID string).
        extraction_date: Extraction date written to every row (``YYYY-MM-DD``).
        engine:          Active SQLAlchemy Engine.

    Returns:
        Number of rows sent to the load step (inserted + skipped duplicates).
    """
    start_time = datetime.now(timezone.utc)
    pages = fetch_all(build_url("stores"))
    raw_path = save("stores", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)

    if count == 0:
        logger.info("stores | API returned 0 items — skipping transform/load")
        record_execution(
            engine, execution_id, "stores",
            status="empty",
            start_time=start_time,
            end_time=datetime.now(timezone.utc),
            records_extracted=0, records_loaded=0,
            source_file=raw_path,
            error_message="API returned 0 items",
        )
        return 0

    df = transform_stores(execution_id, extraction_date)
    loaded = load_stores(df, engine, execution_id)
    record_execution(
        engine, execution_id, "stores",
        status="success",
        start_time=start_time,
        end_time=datetime.now(timezone.utc),
        records_extracted=count, records_loaded=loaded,
        source_file=raw_path,
    )
    logger.info("stores | extracted=%d | loaded=%d", count, loaded)
    return loaded
