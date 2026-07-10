"""Mini-orchestrador para el endpoint events.

Responsabilidad única: Extract → Save raw → Transform → Load para
/api/v3/store_beat/events con filtro de periodo obligatorio.
"""

import logging
from datetime import datetime, timezone

from data_access.execution_tracker import record_execution
from extract.frogmi_client import build_url, fetch_all
from extract.raw_storage import save
from load.loader import load_events
from transform.transformer import transform_events

logger = logging.getLogger(__name__)


def run_events(
    execution_id: str, extraction_date: str, iso_from: str, iso_to: str, engine
) -> int:
    """Execute the full ETL pipeline for the ``store_beat_events`` endpoint.

    Steps:
    1. Extract — download all pages from ``/api/v3/store_beat/events`` for the period.
    2. Save raw — persist JSON to ``raw_data/events/<today>/<execution_id>.json``.
    3. Transform — normalize into a DataFrame (scroll-cursor pagination).
    4. Load — upsert into ``frogmi.store_beat_events`` (INSERT … ON CONFLICT DO NOTHING).

    Args:
        execution_id:    Unique run identifier (UUID string).
        extraction_date: Extraction date written to every row (``YYYY-MM-DD``).
        iso_from:        Period start — ISO 8601 with offset (e.g. ``'2026-06-01T00:00:00-04:00'``).
        iso_to:          Period end  — ISO 8601 with offset.
        engine:          Active SQLAlchemy Engine.

    Returns:
        Number of rows sent to the load step (inserted + skipped duplicates).
    """
    start_time = datetime.now(timezone.utc)
    pages = fetch_all(build_url("events", iso_from, iso_to))
    raw_path = save("events", pages, execution_id)
    count = sum(len(p.get("data", [])) for p in pages)

    if count == 0:
        logger.info("events | API returned 0 items for period — skipping transform/load")
        record_execution(
            engine, execution_id, "events",
            status="empty",
            start_time=start_time,
            end_time=datetime.now(timezone.utc),
            records_extracted=0, records_loaded=0,
            source_file=raw_path,
            error_message=f"No data for period {iso_from} → {iso_to}",
        )
        return 0

    df = transform_events(execution_id, extraction_date)
    loaded = load_events(df, engine, execution_id)
    record_execution(
        engine, execution_id, "events",
        status="success",
        start_time=start_time,
        end_time=datetime.now(timezone.utc),
        records_extracted=count, records_loaded=loaded,
        source_file=raw_path,
    )
    logger.info("events | extracted=%d | loaded=%d", count, loaded)
    return loaded
