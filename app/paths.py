"""Centralized temp-storage path resolution.

AWS Lambda's deployment package (/var/task) is read-only — only /tmp is
writable at runtime. Locally we write under the repo root. Detection is via
AWS_LAMBDA_FUNCTION_NAME, which AWS always sets in the Lambda runtime.

Single source of truth for raw_data location — all modules import
get_raw_dir() instead of re-deriving the path.
"""

import os
from pathlib import Path

_PROJECT_RAW_DIR = Path(__file__).resolve().parent.parent / "raw_data"
_LAMBDA_RAW_DIR = Path("/tmp/raw_data")


def is_lambda() -> bool:
    return os.environ.get("AWS_LAMBDA_FUNCTION_NAME") is not None


def get_raw_dir() -> Path:
    """Return the base raw_data directory for the current environment.

    Lambda  → /tmp/raw_data (only writable path).
    Local   → <repo_root>/raw_data.
    """
    return _LAMBDA_RAW_DIR if is_lambda() else _PROJECT_RAW_DIR