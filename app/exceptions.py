"""Pipeline-level custom exception hierarchy for ETL Frogmi.

Each layer raises its own subclass so the orchestrator and email notifier
can identify exactly where a failure occurred without parsing log text.

Hierarchy:
    ETLError
    ├── ExtractionError          — extract layer (API calls, pagination)
    ├── TransformError           — transform layer (DataFrame normalization)
    │   ├── MissingColumnError
    │   └── TypeCastError
    ├── LoadError                — load layer (DB upsert)
    │   └── UpsertError
    ├── DatabaseError            — data_access layer (engine, connection)
    │   └── DatabaseConnectionError
    └── NotificationError        — notify layer (SMTP delivery)
"""


class ETLError(Exception):
    """Base exception for all ETL pipeline errors.

    Attributes:
        endpoint: Frogmi endpoint being processed when the error occurred.
        stage:    Pipeline stage label (Extract / Transform / Load / Database).
        cause:    Original exception that triggered this one.
    """

    def __init__(
        self,
        message: str,
        endpoint: str = "",
        stage: str = "",
        cause: Exception | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.stage = stage
        self.cause = cause
        super().__init__(message)


# ── Extract layer ──────────────────────────────────────────────────────────────


class ExtractionError(ETLError):
    """Raised when the Extract layer fails (API errors, timeouts, pagination)."""

    def __init__(
        self, message: str, endpoint: str = "", cause: Exception | None = None
    ) -> None:
        super().__init__(message, endpoint=endpoint, stage="Extract", cause=cause)


# ── Transform layer ────────────────────────────────────────────────────────────


class TransformError(ETLError):
    """Raised when the Transform layer fails (schema mismatch, type coercion)."""

    def __init__(
        self, message: str, endpoint: str = "", cause: Exception | None = None
    ) -> None:
        super().__init__(message, endpoint=endpoint, stage="Transform", cause=cause)


class MissingColumnError(TransformError):
    """Required column absent from DataFrame after normalization.

    Attributes:
        column: Name of the column that was expected but not found.
    """

    def __init__(self, column: str, endpoint: str = "") -> None:
        self.column = column
        super().__init__(
            f"Required column '{column}' missing in normalized DataFrame",
            endpoint=endpoint,
        )


class TypeCastError(TransformError):
    """Value cannot be coerced to the expected dtype.

    Attributes:
        column: Column name where the cast failed.
        dtype:  Target dtype that could not be applied.
    """

    def __init__(
        self,
        column: str,
        dtype: str,
        endpoint: str = "",
        cause: Exception | None = None,
    ) -> None:
        self.column = column
        self.dtype = dtype
        super().__init__(
            f"Cannot cast column '{column}' to {dtype}",
            endpoint=endpoint,
            cause=cause,
        )


# ── Load layer ─────────────────────────────────────────────────────────────────


class LoadError(ETLError):
    """Raised when the Load layer fails (DB write error, constraint violation)."""

    def __init__(
        self, message: str, endpoint: str = "", cause: Exception | None = None
    ) -> None:
        super().__init__(message, endpoint=endpoint, stage="Load", cause=cause)


class UpsertError(LoadError):
    """INSERT … ON CONFLICT statement failed.

    Attributes:
        table: Target table that rejected the upsert.
    """

    def __init__(
        self, table: str, endpoint: str = "", cause: Exception | None = None
    ) -> None:
        self.table = table
        super().__init__(
            f"Upsert failed on table frogmi.{table}",
            endpoint=endpoint,
            cause=cause,
        )


# ── Database layer ─────────────────────────────────────────────────────────────


class DatabaseError(ETLError):
    """Raised on PostgreSQL connectivity or query failures."""

    def __init__(self, message: str, cause: Exception | None = None) -> None:
        super().__init__(message, stage="Database", cause=cause)


class DatabaseConnectionError(DatabaseError):
    """Cannot establish connection to PostgreSQL (wrong credentials, VPC, etc.)."""

    def __init__(self, cause: Exception | None = None) -> None:
        super().__init__("Failed to connect to PostgreSQL database", cause=cause)


# ── Notification layer ─────────────────────────────────────────────────────────


class NotificationError(ETLError):
    """Raised when SMTP email delivery fails."""

    def __init__(self, message: str, cause: Exception | None = None) -> None:
        super().__init__(message, stage="Notification", cause=cause)
