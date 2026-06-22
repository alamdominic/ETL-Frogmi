"""Core database query executor — foundation for all DAL repositories.

Moved here from pipeline_validation/repository/base_repository.py.
The original module now re-exports this class for backward compatibility.

Consumed by:
    - data_access.common.sql_repository.DialectSQLRepository
    - pipeline_validation.repository.base_repository (re-export)
    - pipeline_validation.repository.table_repository.TableRepository
"""

import logging

from sqlalchemy import text
from ..error.exceptions import QueryExecutionError

logger = logging.getLogger(__name__)


class BaseRepository:
    """Base class for database repositories.

    Provides core query execution with consistent error handling and logging.
    All database queries should go through execute_query() to ensure uniform
    behaviour across every subclass.

    Attributes:
        engine: SQLAlchemy Engine instance for database connections.

    Example:
        >>> repo = BaseRepository(engine)
        >>> rows = repo.execute_query("SELECT 1 AS n")
    """

    def __init__(self, engine):
        """Initialize repository with a database engine.

        Args:
            engine: SQLAlchemy Engine instance for executing queries.
        """
        self.engine = engine

    def execute_query(self, query: str, params: dict = None) -> list:
        """Execute a SQL query with optional named parameters.

        Uses SQLAlchemy text() for safe parameter binding.
        Manages connection lifecycle and fetches all results.

        Args:
            query:  SQL string with optional :param_name placeholders.
            params: Dict of parameter names to values.  Defaults to {}.

        Returns:
            List of Row objects from fetchall().

        Raises:
            QueryExecutionError: On any execution failure
                (connection error, syntax error, signal interruption, …).

        Example:
            >>> rows = repo.execute_query(
            ...     "SELECT * FROM users WHERE age > :min_age",
            ...     {"min_age": 18},
            ... )
        """
        try:
            with self.engine.connect() as connection:
                result = connection.execute(text(query), params or {})
                return result.fetchall()
        except KeyboardInterrupt as e:
            # PyMySQL can raise KeyboardInterrupt on socket I/O during teardown.
            # Wrap it so callers receive a safe QueryExecutionError.
            logger.warning("Query connection teardown interrupted — %s", e)
            raise QueryExecutionError(query, e)
        except Exception as e:
            logger.error("Query failed — %s", e)
            raise QueryExecutionError(query, e)
