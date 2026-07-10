"""AWS Lambda entry point for the ETL Frogmi pipeline.

Bridges the Lambda runtime to orchestrator.run().
EventBridge fires this daily at 11:50 h (local) with an empty event payload.
To re-run a single endpoint manually, pass {"endpoint": "results"} in the test event.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))

from date_utils import today, yesterday
from orchestrator import run


def handler(event: dict, context) -> dict:
    """Lambda handler invoked by EventBridge or manual test.

    Covers the previous full day (``yesterday`` -> ``today``) so the
    ``events``/``results`` period filter gets a non-zero 24h window instead
    of a zero-second range.

    Args:
        event:   EventBridge payload (empty dict on scheduled runs).
                 Accepts optional key ``"endpoint"`` to run a single pipeline
                 (``"stores"``, ``"users"``, ``"events"``, ``"results"``).
        context: Lambda runtime context (unused).

    Returns:
        Dict with ``status`` and the ``date_from``/``date_to`` processed.
    """
    date_from = yesterday()
    date_to = today()
    endpoint = event.get("endpoint") if isinstance(event, dict) else None

    run(date_from, date_to, endpoint)

    return {
        "status": "ok",
        "date_from": date_from,
        "date_to": date_to,
        "endpoint": endpoint or "all",
    }
