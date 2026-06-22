"""Data Access Layer — shared DB infrastructure for all pipeline packages.

Packages:
    base/   — BaseRepository: core query executor
    common/ — DialectSQLRepository, PipelineRepository: shared SQL-loading logic
"""

from .base.base_repository import BaseRepository
from .common.sql_repository import (
    DialectSQLRepository,
    PipelineRepository,
)

__all__ = ["BaseRepository", "DialectSQLRepository", "PipelineRepository"]
