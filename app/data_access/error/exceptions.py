class QueryExecutionError(Exception):
    """Raised when a database query fails.

    Wraps the original exception to provide a consistent error type
    across all repository classes.

    Attributes:
        query: SQL query that caused the failure.
        cause: Original exception.
    """

    def __init__(self, query: str, cause: Exception):
        self.query = query
        self.cause = cause
        super().__init__(f"Query execution failed: {cause}")
