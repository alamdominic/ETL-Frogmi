"""SQLAlchemy engine factory for PostgreSQL.

Single source of truth for engine creation.
Consumed by orchestrator and load layer.
"""

from sqlalchemy import create_engine, Engine

from .postgres_config import PostgreSQLConfig


def build_engine() -> Engine:
    """Create and return a SQLAlchemy Engine connected to the project's PostgreSQL database.

    Reads connection parameters from environment variables (via ``PostgreSQLConfig``),
    assembles a ``postgresql+psycopg2://`` connection URL, and creates an engine
    with a 10-second connection timeout.

    This is the single place in the codebase where the engine is constructed.
    All orchestrators and the load layer call this function instead of creating
    their own engines.

    **Important:** Always call ``engine.dispose()`` after use to release
    connection-pool resources (the orchestrators do this in a ``finally`` block).

    Returns:
        SQLAlchemy ``Engine`` instance ready for use with pandas ``to_sql()``
        or direct SQL execution.

    Raises:
        EnvironmentError: If any required ``POSTGRES_*`` environment variable
                          is missing (raised by ``PostgreSQLConfig``).
        sqlalchemy.exc.OperationalError: If the database is unreachable when
                                          a connection is first attempted.

    Example:
        >>> engine = build_engine()
        >>> try:
        ...     # use engine
        ... finally:
        ...     engine.dispose()
    """
    cfg = PostgreSQLConfig()
    url = (
        f"postgresql+psycopg2://{cfg.get_user()}:{cfg.get_password()}"
        f"@{cfg.get_host()}:{cfg.get_port()}/{cfg.get_database()}"
    )
    return create_engine(url, connect_args={"connect_timeout": 10})
