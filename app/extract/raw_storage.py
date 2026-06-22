"""Extraction layer — raw JSON persistence.

Saves the full list of raw API pages to disk under:
    raw_data/<endpoint>/<YYYY-MM-DD>/<execution_id>.json

One file per ETL run per endpoint, preserving the exact API response
(including 'data', 'links', 'meta') for auditability and re-processing.
"""

import json
import logging
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)

_RAW_DIR = Path(__file__).resolve().parent.parent.parent / "raw_data"


def save(endpoint: str, pages: list[dict], execution_id: str) -> Path:
    """Persist all raw API pages from a single ETL run to a JSON file on disk.

    Writes the exact list returned by ``fetch_all()`` — including ``'data'``,
    ``'links'``, and ``'meta'`` from each page — without any modification.
    This preserves the original API response for auditing and allows re-running
    the transform/load step later without hitting the API again.

    File is written to::

        raw_data/<endpoint>/<YYYY-MM-DD>/<execution_id>.json

    where the date is today's date at the time of the call.  If the directory
    does not exist it is created automatically.

    Args:
        endpoint:     Name of the API resource being saved.
                      Used as the first-level subdirectory name
                      (e.g. ``'stores'``, ``'results'``, ``'events'``).
        pages:        List of raw page dictionaries returned by ``fetch_all()``.
                      Each element is one full API response page.
        execution_id: UUID string uniquely identifying this ETL run.
                      Used as the filename so each run's raw data is kept separate.

    Returns:
        Absolute ``Path`` to the file that was written.
        Pass this to a transformer if you need to process it immediately,
        or log it for future reference.

    Example:
        >>> from extract.frogmi_client import build_url, fetch_all
        >>> from extract.raw_storage import save
        >>> pages = fetch_all(build_url("stores"))
        >>> path = save("stores", pages, "a1b2c3d4-...")
        >>> print(path)  # raw_data/stores/2026-06-22/a1b2c3d4-....json
    """
    today = date.today().isoformat()
    out_dir = _RAW_DIR / endpoint / today
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = out_dir / f"{execution_id}.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(pages, f, indent=2, ensure_ascii=False)

    record_count = sum(len(p.get("data", [])) for p in pages)
    logger.info(
        "Raw saved | endpoint=%s | pages=%d | records=%d | path=%s",
        endpoint,
        len(pages),
        record_count,
        out_path,
    )
    return out_path