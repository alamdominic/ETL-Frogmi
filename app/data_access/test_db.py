"""Database connection test script.

Verifies connectivity to the PostgreSQL database defined in .env
and runs basic diagnostic queries.

Usage:
    python test_db.py
"""

from sqlalchemy import create_engine, text

from app.data_access.postgres_config import PostgreSQLConfig


def build_engine():
    cfg = PostgreSQLConfig()
    url = (
        f"postgresql+psycopg2://{cfg.get_user()}:{cfg.get_password()}"
        f"@{cfg.get_host()}:{cfg.get_port()}/{cfg.get_database()}"
    )
    return create_engine(url, connect_args={"connect_timeout": 10})


def test_connection(engine):
    print("\n[1] Basic connectivity")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1 AS ok"))
        row = result.fetchone()
        assert row[0] == 1, "SELECT 1 failed"
    print("    OK")


def test_server_info(engine):
    print("\n[2] Server version")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT version()"))
        version = result.fetchone()[0]
    print(f"    {version}")


def test_current_db(engine):
    print("\n[3] Current database / user")
    with engine.connect() as conn:
        result = conn.execute(text("SELECT current_database(), current_user"))
        db, user = result.fetchone()
    print(f"    database : {db}")
    print(f"    user     : {user}")


def test_list_schemas(engine):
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


def test_list_tables(engine, schema: str = "public"):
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


def main():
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
