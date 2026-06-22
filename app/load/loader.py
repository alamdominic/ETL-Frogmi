"""Load layer — upsert normalized DataFrames into PostgreSQL frogmi schema.

Strategy: INSERT ... ON CONFLICT DO NOTHING via SQLAlchemy PostgreSQL dialect.
No temp tables needed — requires only INSERT privilege on target tables.
"""

import logging

import pandas as pd
from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import insert as pg_insert

logger = logging.getLogger(__name__)

_SCHEMA = "frogmi"


# ── Internal helper ────────────────────────────────────────────────────────────


def _make_insert_ignore(pk_cols: list[str]):
    """Create a ``pandas.to_sql`` compatible method that uses INSERT … ON CONFLICT DO NOTHING.

    pandas' built-in ``to_sql`` with ``if_exists='append'`` issues plain INSERT
    statements that raise an error on duplicate primary keys.  This factory
    returns a replacement method that uses PostgreSQL's ``INSERT … ON CONFLICT
    DO NOTHING`` instead, so duplicate rows are silently skipped rather than
    causing an error.

    The returned function is passed directly to the ``method=`` parameter of
    ``pandas.DataFrame.to_sql()``.

    Args:
        pk_cols: List of column names that form the primary key (or unique
                 constraint) to conflict on.  Example: ``['id']`` or
                 ``['result_id', 'alternative_id']``.

    Returns:
        A callable compatible with the ``pandas.to_sql`` ``method=`` signature::

            method(table, conn, keys, data_iter) -> None
    """
    def method(table, conn, keys, data_iter):
        data = [dict(zip(keys, row)) for row in data_iter]
        stmt = (
            pg_insert(table.table)
            .values(data)
            .on_conflict_do_nothing(index_elements=pk_cols)
        )
        conn.execute(stmt)
    return method


def _load(
    df: pd.DataFrame,
    engine: Engine,
    target_table: str,
    pk_cols: list[str],
) -> int:
    """Write a DataFrame to a PostgreSQL table, skipping rows that already exist.

    Uses ``INSERT … ON CONFLICT DO NOTHING`` so the function is safe to call
    multiple times with overlapping data — previously loaded rows are silently
    ignored, and only genuinely new rows are inserted.

    If the DataFrame is empty, the function returns 0 immediately without
    opening a database connection.

    Args:
        df:           DataFrame to load.  Column names must match the target
                      table's column names exactly.
        engine:       Active SQLAlchemy Engine pointed at the PostgreSQL database.
        target_table: Name of the table inside the ``frogmi`` schema
                      (e.g. ``'stores'``, ``'store_beat_events'``).
        pk_cols:      Primary key column(s) used for conflict detection.
                      Examples: ``['id']``, ``['result_id', 'alternative_id']``.

    Returns:
        Total number of rows in the DataFrame (inserted rows + skipped duplicates).
        Does NOT return only inserted rows — use DB-side counts if you need that.
    """
    if df.empty:
        return 0

    df.to_sql(
        target_table,
        engine,
        schema=_SCHEMA,
        if_exists="append",
        index=False,
        method=_make_insert_ignore(pk_cols),
    )
    return len(df)


# ── Public load functions ──────────────────────────────────────────────────────


def load_stores(df: pd.DataFrame, engine: Engine, _execution_id: str) -> int:
    """Upsert the stores DataFrame into ``frogmi.stores``.

    Rows are identified by ``id`` (Frogmi store ID).  Existing rows with the
    same ID are left unchanged (ON CONFLICT DO NOTHING).

    Args:
        df:            DataFrame produced by ``transform_stores()``.
        engine:        Active SQLAlchemy Engine.
        _execution_id: ETL run UUID (unused here; kept for interface consistency).

    Returns:
        Number of rows in ``df`` (inserted + skipped duplicates).
    """
    total = _load(df, engine, "stores", ["id"])
    logger.info("load_stores | rows=%d", total)
    return total


def load_users(df: pd.DataFrame, engine: Engine, _execution_id: str) -> int:
    """Upsert the users DataFrame into ``frogmi.users``.

    Rows are identified by ``id`` (Frogmi user ID).  Existing rows with the
    same ID are left unchanged (ON CONFLICT DO NOTHING).

    Args:
        df:            DataFrame produced by ``transform_users()``.
        engine:        Active SQLAlchemy Engine.
        _execution_id: ETL run UUID (unused here; kept for interface consistency).

    Returns:
        Number of rows in ``df`` (inserted + skipped duplicates).
    """
    total = _load(df, engine, "users", ["id"])
    logger.info("load_users | rows=%d", total)
    return total


def load_events(df: pd.DataFrame, engine: Engine, _execution_id: str) -> int:
    """Upsert the events DataFrame into ``frogmi.store_beat_events``.

    Rows are identified by ``id`` (Frogmi event ID).  Existing rows with the
    same ID are left unchanged (ON CONFLICT DO NOTHING).

    Args:
        df:            DataFrame produced by ``transform_events()``.
        engine:        Active SQLAlchemy Engine.
        _execution_id: ETL run UUID (unused here; kept for interface consistency).

    Returns:
        Number of rows in ``df`` (inserted + skipped duplicates).
    """
    total = _load(df, engine, "store_beat_events", ["id"])
    logger.info("load_events | rows=%d", total)
    return total


def load_results(
    dfs: dict[str, pd.DataFrame], engine: Engine, _execution_id: str
) -> dict[str, int]:
    """Upsert results and their alternatives into PostgreSQL in FK-safe order.

    Must load ``store_beat_results`` before ``result_alternatives`` because
    alternatives have a foreign key pointing to results.  Loading in reverse
    order would cause FK constraint violations.

    Args:
        dfs:           Dictionary produced by ``transform_results()``::

                           {
                               "store_beat_results":  pd.DataFrame,
                               "result_alternatives": pd.DataFrame,
                           }

        engine:        Active SQLAlchemy Engine.
        _execution_id: ETL run UUID (unused here; kept for interface consistency).

    Returns:
        Dictionary with row counts per table::

            {
                "store_beat_results":  <int>,   # rows sent to load (inserted + skipped)
                "result_alternatives": <int>,
            }
    """
    counts = {}
    counts["store_beat_results"] = _load(
        dfs["store_beat_results"], engine, "store_beat_results", ["id"]
    )
    counts["result_alternatives"] = _load(
        dfs["result_alternatives"], engine, "result_alternatives",
        ["result_id", "alternative_id"]
    )
    logger.info(
        "load_results | results=%d | alternatives=%d",
        counts["store_beat_results"],
        counts["result_alternatives"],
    )
    return counts
