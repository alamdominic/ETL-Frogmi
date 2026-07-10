"""Database connection test script.

Verifies connectivity to the PostgreSQL database defined in .env
and runs basic diagnostic queries.

Usage:
    python test_db.py
"""

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.data_access.postgres_config import PostgreSQLConfig


def build_engine() -> Engine:
    """Create a standalone SQLAlchemy Engine for diagnostic use.

    Duplicates ``data_access.engine.build_engine()`` intentionally — this
    script is meant to be run independently of the main ETL package to
    smoke-test connectivity before running the pipeline.

    Returns:
        SQLAlchemy Engine connected to the PostgreSQL database configured
        via ``POSTGRES_*`` environment variables, with a 10-second connect
        timeout.

    Raises:
        EnvironmentError: If a required ``POSTGRES_*`` variable is missing.
    """
    cfg = PostgreSQLConfig()
    url = (
        f"postgresql+psycopg2://{cfg.get_user()}:{cfg.get_password()}"
        f"@{cfg.get_host()}:{cfg.get_port()}/{cfg.get_database()}"
    )
    return create_engine(url, connect_args={"connect_timeout": 10})


def test_connection(engine: Engine) -> None:
    """Run ``SELECT 1`` to confirm the engine can open a connection.

    Prints progress to stdout and raises via ``assert`` if the round-trip
    value does not match expectations.

    Args:
        engine: Active SQLAlchemy Engine to test.

    Raises:
        AssertionError: If the query does not return ``1``.
    """
    print("\n[1] Basic connectivity")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1 AS ok"))
        row = result.fetchone()
        assert row[0] == 1, "SELECT 1 failed"
    print("    OK")


def test_server_info(engine: Engine) -> None:
    """Print the PostgreSQL server version string.

    Args:
        engine: Active SQLAlchemy Engine to query.
    """
    print("\n[2] Server version")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT version()"))
        version = result.fetchone()[0]
    print(f"    {version}")


def test_current_db(engine: Engine) -> None:
    """Print the database name and user the engine is currently connected as.

    Args:
        engine: Active SQLAlchemy Engine to query.
    """
    print("\n[3] Current database / user")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT current_database(), current_user"))
        db, user = result.fetchone()
    print(f"    database : {db}")
    print(f"    user     : {user}")


def test_list_schemas(engine: Engine) -> None:
    """List all non-system schemas visible to the current database user.

    Excludes ``pg_catalog`` and ``information_schema``. Useful to confirm
    the ``frogmi`` schema exists and is reachable with current privileges.

    Args:
        engine: Active SQLAlchemy Engine to query.
    """
    print("\n[4] Schemas visible to current user")
    query = """
        SELECT schema_name
        FROM information_schema.schemata
        WHERE schema_name NOT IN ('pg_catalog', 'information_schema')
        ORDER BY schema_name
    """
    with engine.connect() as conn:
        rows = conn.execute(text(query)).fetchall()
    for row in rows:
        print(f"    - {row[0]}")


def test_list_tables(engine: Engine, schema: str = "public") -> None:
    """List base tables in the given schema.

    Args:
        engine: Active SQLAlchemy Engine to query.
        schema: Schema name to inspect. Defaults to ``"public"`` — pass
                ``"frogmi"`` to verify the ETL target schema.
    """
    print(f"\n[5] Tables in schema '{schema}'")
    query = """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = :schema
          AND table_type = 'BASE TABLE'
        ORDER BY table_name
    """
    with engine.connect() as conn:
        rows = conn.execute(text(query), {"schema": schema}).fetchall()
    if rows:
        for row in rows:
            print(f"    - {row[0]}")
    else:
        print(f"    (no tables found in schema '{schema}')")


def main() -> None:
    """Run all diagnostic tests against the configured PostgreSQL database.

    Prints connection settings, executes each test function in sequence,
    tolerates individual test failures (prints the error and continues),
    and reports a final pass/fail summary. Always disposes the engine
    before exiting.
    """
    print("=" * 50)
    print("PostgreSQL connection test")
    print("=" * 50)

    cfg = PostgreSQLConfig()
    print(f"  host : {cfg.get_host()}")
    print(f"  port : {cfg.get_port()}")
    print(f"  db   : {cfg.get_database()}")
    print(f"  user : {cfg.get_user()}")

    engine = build_engine()

    tests = [
        test_connection,
        test_server_info,
        test_current_db,
        test_list_schemas,
        test_list_tables,
    ]

    passed = 0
    for test in tests:
        try:
            test(engine)
            passed += 1
        except Exception as e:
            print(f"    FAILED — {e}")

    print("\n" + "=" * 50)
    print(f"Result: {passed}/{len(tests)} tests passed")
    print("=" * 50)

    engine.dispose()


if __name__ == "__main__":
    main()
