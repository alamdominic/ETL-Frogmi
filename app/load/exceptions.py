"""Load-layer exceptions for ETL Frogmi.

Re-exports the relevant subset of the pipeline exception hierarchy so that
loader modules can import from their own package without crossing layer
boundaries.
"""

from exceptions import LoadError, UpsertError

__all__ = ["LoadError", "UpsertError"]
