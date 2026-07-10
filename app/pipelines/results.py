"""Mini-orchestrador para el endpoint results.

Responsabilidad única: Extract → Save raw → Transform → Load para
/api/v3/store_beat/results con filtro de periodo obligatorio.
Carga en dos tablas: store_beat_results y result_alternatives (orden FK-safe).
"""

import logging
from datetime import datetime, timezone

from data_access.execution_tracker import record_execution
from extract.frogmi_client import build_url, fetch_all
from extract.raw_storage import save
from load.loader import load_results
from transform.transformer import transform_results

logger = logging.getLogger(__name__)


def run_results(
    execution_id: str, extraction_date: str, iso_from: str, iso_to: str, engine
) -> dict[str, int]:
    """Execute the full ETL pipeline for the ``store_beat_results`` endpoint.

    Steps:
    1. Extract — download all pages from ``/api/v3/store_beat/results`` for the period.
    2. Save raw — persist JSON to ``raw_data/results/<today>/<execution_id>.json``.
    3. Transform — produce two DataFrames: ``store_beat_results`` and ``result_alternatives``.
    4. Load — upsert both in FK-safe order (results first, then alternatives).

    Args:
        execution_id:    Unique run identifier (UUID string).
        extraction_date: Extraction date written to every row (``YYYY-MM-DD``).
        iso_from:        Period start — ISO 8601 with offset.
        iso_to:          Period end  — ISO 8601 with offset.
        engine:          Active SQLAlchemy Engine.

    Returns:
        Row counts per table::

            {
                "store_beat_results":  <int>,
                "result_alternatives": <int>,
            }
    """
    start_time = datetime.now(timezone.utc)
    pages = fetch_all(build_url("results", iso_from, iso_to))
    raw_path = save("results", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)

    if count == 0:
        logger.info("results | API returned 0 items for period — skipping transform/load")
        record_execution(
            engine, execution_id, "results",
            status="empty",
            start_time=start_time,
            end_time=datetime.now(timezone.utc),
            records_extracted=0, records_loaded=0,
            source_file=raw_path,
            error_message=f"No data for period {iso_from} → {iso_to}",
        )
        return {"store_beat_results": 0, "result_alternatives": 0}

    dfs = transform_results(execution_id, extraction_date)
    counts = load_results(dfs, engine, execution_id)
    record_execution(
        engine, execution_id, "results",
        status="success",
        start_time=start_time,
        end_time=datetime.now(timezone.utc),
        records_extracted=count,
        records_loaded=counts["store_beat_results"],
        source_file=raw_path,
    )
    logger.info(
        "results | extracted=%d | results=%d | alternatives=%d",
        count,
        counts["store_beat_results"],
        counts["result_alternatives"],
    )
    return counts
