"""Shared SQL-loading and query-building logic for all pipeline repositories.

Two classes are provided:

``DialectSQLRepository``
    Extends BaseRepository with dialect resolution and a helper for loading
    dialect-specific SQL files.  Used by any repository that needs to pick
    between a ``_mysql.sql`` and a ``_postgres.sql`` variant.

``PipelineRepository``
    Extends DialectSQLRepository with the canonical _load_sql / _build_query /
    get_row_count / get_pk_values API shared by every count-and-audit pipeline.
    Subclasses only need to declare ``_sql_dir``.

Consumed by:
    - pipeline_count.repository.count_repository.AuditRepository
    - pipeline_normalization.repository.normalization_repository.NormalizationRepository
    - pipeline_validation.repository.table_repository.TableRepository (DialectSQLRepository only)
"""

import logging
from abc import abstractmethod
from pathlib import Path

from sqlalchemy import Engine

from ..base.base_repository import BaseRepository

logger = logging.getLogger(__name__)


class DialectSQLRepository(BaseRepository):
    """BaseRepository + dialect resolution + dialect-aware SQL file loading.

    Resolves the engine dialect once at construction and exposes
    ``_load_dialect_sql(sql_dir, name)`` so subclasses can load the right
    ``<name>_mysql.sql`` or ``<name>_postgres.sql`` file without repeating
    the mapping logic.

    Attributes:
        engine:    Inherited SQLAlchemy Engine.
        _dialect:  Resolved suffix — ``"mysql"`` or ``"postgres"``.

    Example:
        >>> class MyRepo(DialectSQLRepository):
        ...     def get_data(self, schema, table):
        ...         sql_dir = Path(__file__).parent.parent / "sql" / "queries"
        ...         query = self._load_dialect_sql(sql_dir, "fetch_rows")
        ...         return self.execute_query(query, {"schema": schema, "table": table})
    """

    def __init__(self, engine: Engine):
        super().__init__(engine)
        self._dialect = self._resolve_dialect()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_dialect(self) -> str:
        """Map the SQLAlchemy engine dialect to a SQL file suffix.

        Returns:
            ``"mysql"``    for MySQL engines.
            ``"postgres"`` for PostgreSQL engines.
            ``"mysql"``    for any unknown dialect (logs a warning).
        """
        name = self.engine.dialect.name.lower()
        if name == "postgresql":
            return "postgres"
        if name == "mysql":
            return "mysql"
        logger.warning("Unknown dialect '%s' — defaulting to mysql", name)
        return "mysql"

    def _load_dialect_sql(self, sql_dir: Path, name: str) -> str:
        """Load ``<sql_dir>/<name>_<dialect>.sql`` and return its text.

        Args:
            sql_dir: Directory that contains the SQL files.
            name:    File base name without dialect suffix or extension
                     (e.g. ``"count_rows"``).

        Returns:
            Raw SQL template string ready for ``str.format()`` interpolation.

        Raises:
            FileNotFoundError: If the resolved file path does not exist.
        """
        path = sql_dir / f"{name}_{self._dialect}.sql"
        return path.read_text(encoding="utf-8")


class PipelineRepository(DialectSQLRepository):
    """DialectSQLRepository + canonical pipeline query API.

    Adds the three methods shared by every count-and-audit pipeline
    repository: ``_build_query``, ``get_row_count``, and ``get_pk_values``.

    Subclasses declare ``_sql_dir`` (a ``Path`` to the SQL template directory)
    and inherit everything else.

    Attributes:
        engine:    Inherited SQLAlchemy Engine.
        _dialect:  Resolved dialect suffix.
        _sql_dir:  Directory containing ``count_rows_<dialect>.sql`` and
                   ``select_pk_<dialect>.sql``.  Must be overridden.

    Example:
        >>> class MyPipelineRepo(PipelineRepository):
        ...     @property
        ...     def _sql_dir(self) -> Path:
        ...         return Path(__file__).parent.parent / "sql" / "repository"
        ...
        >>> repo = MyPipelineRepo(engine)
        >>> count = repo.get_row_count("schema", "table", "id")
        >>> pks   = repo.get_pk_values("schema", "table", "id")
    """

    # ------------------------------------------------------------------
    # Subclass contract
    # ------------------------------------------------------------------

    @property
    @abstractmethod
    def _sql_dir(self) -> Path:
        """Path to the directory containing the dialect-specific SQL templates."""

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _load_sql(self, name: str) -> str:
        """Load ``<name>_<dialect>.sql`` from ``self._sql_dir``.

        Args:
            name: SQL file base name (e.g. ``"count_rows"``).

        Returns:
            Raw SQL template string with ``{placeholders}`` for interpolation.

        Raises:
            FileNotFoundError: If the SQL file does not exist.
        """
        return self._load_dialect_sql(self._sql_dir, name)

    def _build_query(
        self,
        filename: str,
        schema: str,
        table: str,
        pk_column: str,
        window_clause: str = "",
    ) -> str:
        """Load a SQL template and interpolate structural identifiers.

        Identifiers are injected via ``str.format()`` — NOT via SQLAlchemy
        bind params — because database drivers do not allow parameterised
        table/column names.

        Args:
            filename:      SQL template base name (e.g. ``"count_rows"``).
            schema:        Database schema name.
            table:         Table name.
            pk_column:     Primary key column name.
            window_clause: Optional WHERE/window filter (default ``""``).

        Returns:
            Executable SQL string with all identifiers resolved.
        """
        template = self._load_sql(filename)
        return template.format(
            schema=schema,
            table=table,
            pk_column=pk_column,
            window_clause=window_clause,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_row_count(
        self,
        schema: str,
        table: str,
        pk_column: str,
        window_clause: str = "",
    ) -> int:
        """Return the row count for a table using COUNT on the PK column.

        Args:
            schema:        Database schema name.
            table:         Table name.
            pk_column:     Primary key column to count (avoids COUNT(*) ambiguity).
            window_clause: Optional WHERE clause to filter rows.
                           Example: ``"WHERE updated_at >= CURRENT_DATE - INTERVAL 1 DAY"``

        Returns:
            Row count as ``int``, or ``0`` on any error.
        """
        try:
            query = self._build_query(
                "count_rows", schema, table, pk_column, window_clause
            )
            result = self.execute_query(query)
            return int(result[0][0]) if result else 0
        except Exception as e:
            logger.error("get_row_count(%s.%s) failed — %s", schema, table, e)
            return 0

    def get_pk_values(
        self,
        schema: str,
        table: str,
        pk_column: str,
        window_clause: str = "",
    ) -> list:
        """Return all PK values from a table for set-intersection comparison.

        Args:
            schema:        Database schema name.
            table:         Table name.
            pk_column:     Primary key column to select.
            window_clause: Optional WHERE clause to filter rows.

        Returns:
            Flat list of PK values, or ``[]`` on any error.
        """
        try:
            query = self._build_query(
                "select_pk", schema, table, pk_column, window_clause
            )
            result = self.execute_query(query)
            return [row[0] for row in result] if result else []
        except Exception as e:
            logger.error("get_pk_values(%s.%s) failed — %s", schema, table, e)
            return []
