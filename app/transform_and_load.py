"""One-off: transform raw JSON from disk and load into PostgreSQL.

Skips extraction. Reads existing files from raw_data/.

Usage:
    python transform_and_load.py --date 2026-06-19 --execution-id 1a78f503-3326-4eea-b26f-7fdd51557cd2
    python transform_and_load.py --date 2026-06-19 --execution-id 1a78f503... --endpoint stores
"""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from log_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

from data_access.engine import build_engine
from load.loader import load_results, load_stores, load_users
from transform.transformer import transform_results, transform_stores, transform_users

VALID_ENDPOINTS = {"stores", "users", "results"}


def main():
    """CLI entry point for transforming and loading data from an existing raw file.

    This script is used when extraction already happened (a raw JSON file exists
    on disk) but the transform/load step needs to be re-run — for example after
    fixing a bug in the transformer, or to load data from a previous run that
    failed at the load step.

    It does NOT contact the Frogmi API.  It reads the raw file identified by
    the given ``--date`` and ``--execution-id`` arguments, transforms it, and
    loads the result into PostgreSQL.

    Command-line arguments:
        --date          Extraction date in ``YYYY-MM-DD`` format.  Used to
                        locate the raw file under ``raw_data/<endpoint>/<date>/``.
        --execution-id  UUID of the original ETL run.  The raw file is named
                        ``<execution_id>.json`` inside the date directory.
        --endpoint      (Optional) Restrict processing to one endpoint.
                        Accepted values: ``stores``, ``users``, ``results``.
                        If omitted, all three endpoints are processed.

    Example usage::

        python transform_and_load.py --date 2026-06-19 --execution-id 1a78f503-...
        python transform_and_load.py --date 2026-06-19 --execution-id 1a78f503-... --endpoint stores

    Raises:
        SystemExit(1): If the raw file is not found for the given date and
                       execution_id combination.
    """
    parser = argparse.ArgumentParser(description="Transform + Load from disk")
    parser.add_argument("--date", required=True, help="Extraction date (YYYY-MM-DD)")
    parser.add_argument("--execution-id", required=True, dest="execution_id",
                        help="UUID of the ETL run to process")
    parser.add_argument("--endpoint", choices=list(VALID_ENDPOINTS),
                        help="Process only this endpoint (default: all)")
    args = parser.parse_args()

    engine = build_engine()
    date = args.date
    eid = args.execution_id
    endpoint = args.endpoint

    logger.info(
        "transform_and_load | date=%s | execution_id=%s | endpoint=%s",
        date, eid, endpoint or "all",
    )

    try:
        if endpoint in (None, "stores"):
            df = transform_stores(eid, date)
            load_stores(df, engine, eid)
            logger.info("stores done | rows=%d", len(df))

        if endpoint in (None, "users"):
            df = transform_users(eid, date)
            load_users(df, engine, eid)
            logger.info("users done | rows=%d", len(df))

        if endpoint in (None, "results"):
            dfs = transform_results(eid, date)
            load_results(dfs, engine, eid)
            logger.info(
                "results done | results=%d | alternatives=%d",
                len(dfs["store_beat_results"]),
                len(dfs["result_alternatives"]),
            )

        print("Done ✓")

    except FileNotFoundError as e:
        logger.error("File not found: %s", e)
        sys.exit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
