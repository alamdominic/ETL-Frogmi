"""Transform layer — raw JSON pages → normalized DataFrames.

Reads from: raw_data/<endpoint>/<extraction_date>/<execution_id>.json
Returns:    pandas DataFrames aligned to staging DDLs.

Normalizations applied to all string fields:
  - .strip()  — removes leading/trailing whitespace
  - .lower()  — enforces consistent casing for text fields
  UUIDs and structured identifiers are kept as-is.
"""

import json
import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

_RAW_DIR = Path(__file__).resolve().parent.parent.parent / "raw_data"


# ── Helpers ────────────────────────────────────────────────────────────────────


def _load_pages(endpoint: str, execution_id: str, extraction_date: str) -> list[dict]:
    """Read the raw JSON file produced by ``raw_storage.save()`` and return its contents.

    The file path is constructed from the three parameters using the same
    directory structure used during extraction:
    ``raw_data/<endpoint>/<extraction_date>/<execution_id>.json``

    Args:
        endpoint:       Name of the API resource (``'stores'``, ``'users'``,
                        ``'results'``, ``'events'``).
        execution_id:   UUID of the ETL run.  Must match the run that wrote the file.
        extraction_date: Date the extraction ran, in ``YYYY-MM-DD`` format.
                         Used as the subdirectory name under the endpoint folder.

    Returns:
        List of raw page dictionaries exactly as saved by ``raw_storage.save()``.
        Each element is one full API response page (with ``'data'``, ``'links'``,
        ``'meta'``).

    Raises:
        FileNotFoundError: If no raw file exists for the given combination of
                           endpoint, extraction_date, and execution_id.
    """
    path = _RAW_DIR / endpoint / extraction_date / f"{execution_id}.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _clean(value) -> str | None:
    """Normalize a text value to a clean, lowercase string, or ``None`` if empty.

    Applied to every free-text field in the API (names, addresses, emails, etc.)
    to ensure consistent casing and no accidental whitespace in the database.

    Conversion steps:
    1. Return ``None`` immediately if the value is ``None``.
    2. Cast to ``str`` (handles numbers or booleans passed by mistake).
    3. Strip leading/trailing whitespace.
    4. Convert to lowercase.
    5. Return ``None`` if the result is an empty string (was blank/whitespace-only).

    Args:
        value: Any scalar value — typically a string from the API JSON.

    Returns:
        Cleaned lowercase string, or ``None`` if the input was empty or null.

    Example:
        >>> _clean("  Walmart Norte  ")
        'walmart norte'
        >>> _clean(None)
        None
        >>> _clean("   ")
        None
    """
    if value is None:
        return None
    s = str(value).strip().lower()
    return s or None


# ── stores ─────────────────────────────────────────────────────────────────────


def transform_stores(execution_id: str, extraction_date: str) -> pd.DataFrame:
    """Convert raw stores JSON pages into a normalized DataFrame for the staging table.

    Reads the raw file saved by ``raw_storage.save()`` and flattens each store
    record from the nested JSON:API structure into a flat row.  Related entities
    (brand, zone) are extracted as their foreign-key IDs only.

    Columns produced (one row per store):
        - ``id``                 — Frogmi store ID (primary key).
        - ``code``               — Store code (cleaned).
        - ``name``               — Store name (cleaned).
        - ``active``             — Whether the store is currently active (bool).
        - ``full_address``       — Human-readable address (cleaned).
        - ``latitude``           — GPS latitude coordinate (float or None).
        - ``longitude``          — GPS longitude coordinate (float or None).
        - ``frogmi_created_at``  — Timestamp when the store was created in Frogmi (UTC).
        - ``brand_id``           — ID of the brand this store belongs to.
        - ``zone_id``            — ID of the zone this store belongs to.
        - ``extraction_date``    — Date this ETL run executed (``YYYY-MM-DD``).
        - ``source_endpoint``    — Always ``'stores'`` (for traceability).
        - ``etl_execution_id``   — UUID of this ETL run (for traceability).

    Args:
        execution_id:    UUID identifying the ETL run (used to locate the raw file).
        extraction_date: Date the extraction ran (``YYYY-MM-DD``), used to locate
                         the raw file and to populate the ``extraction_date`` column.

    Returns:
        pandas DataFrame with one row per store and the columns listed above.
        ``frogmi_created_at`` is timezone-aware (UTC); invalid timestamps become NaT.
    """
    pages = _load_pages("stores", execution_id, extraction_date)
    rows = []

    for page in pages:
        for item in page.get("data", []):
            attrs = item.get("attributes", {})
            rels = item.get("relationships", {})
            coords = attrs.get("coordinates") or {}

            rows.append({
                "id":                item["id"],
                "code":              _clean(attrs.get("code")),
                "name":              _clean(attrs.get("name")),
                "active":            bool(attrs.get("active")),
                "full_address":      _clean(attrs.get("full_address")),
                "latitude":          coords.get("latitude"),
                "longitude":         coords.get("longitude"),
                "frogmi_created_at": attrs.get("created_at"),
                "brand_id":          ((rels.get("brands") or {}).get("data") or {}).get("id"),
                "zone_id":           ((rels.get("zones") or {}).get("data") or {}).get("id"),
                "extraction_date":   extraction_date,
                "source_endpoint":   "stores",
                "etl_execution_id":  execution_id,
            })

    df = pd.DataFrame(rows)
    df["frogmi_created_at"] = pd.to_datetime(df["frogmi_created_at"], utc=True, errors="coerce")
    logger.info("transform_stores | rows=%d", len(df))
    return df


# ── users ──────────────────────────────────────────────────────────────────────


def transform_users(execution_id: str, extraction_date: str) -> pd.DataFrame:
    """Convert raw users JSON pages into a normalized DataFrame for the staging table.

    Reads the raw file and flattens each user record.  If a user has multiple
    roles, they are joined into a single comma-separated string.

    Columns produced (one row per user):
        - ``id``                — Frogmi user ID (primary key).
        - ``name``              — First name (cleaned).
        - ``last_name``         — Last name (cleaned).
        - ``email``             — Email address (cleaned + lowercased).
        - ``active``            — Whether the user account is active (bool).
        - ``role``              — Comma-separated role list (cleaned), or None.
        - ``extraction_date``   — Date this ETL run executed (``YYYY-MM-DD``).
        - ``source_endpoint``   — Always ``'users'`` (for traceability).
        - ``etl_execution_id``  — UUID of this ETL run (for traceability).

    Args:
        execution_id:    UUID identifying the ETL run (used to locate the raw file).
        extraction_date: Date the extraction ran (``YYYY-MM-DD``).

    Returns:
        pandas DataFrame with one row per user and the columns listed above.
    """
    pages = _load_pages("users", execution_id, extraction_date)
    rows = []

    for page in pages:
        for item in page.get("data", []):
            attrs = item.get("attributes", {})
            roles = attrs.get("roles") or []
            role = _clean(", ".join(roles)) if roles else None

            rows.append({
                "id":               item["id"],
                "name":             _clean(attrs.get("name")),
                "last_name":        _clean(attrs.get("last_name")),
                "email":            _clean(attrs.get("email")),
                "active":           bool(attrs.get("active")),
                "role":             role,
                "extraction_date":  extraction_date,
                "source_endpoint":  "users",
                "etl_execution_id": execution_id,
            })

    df = pd.DataFrame(rows)
    logger.info("transform_users | rows=%d", len(df))
    return df


# ── results ────────────────────────────────────────────────────────────────────


def transform_results(
    execution_id: str, extraction_date: str
) -> dict[str, pd.DataFrame]:
    """Convert raw results JSON pages into two normalized DataFrames for staging.

    Results represent answers to questionnaire tasks completed by field agents
    during store visits.  Each result can be one of several question types:

    - **Non-MultipleChoice** (text, numeric, date, photo, etc.): the answer is
      stored as a plain string in ``answer_text``; no alternatives rows are created.
    - **MultipleChoice**: ``answer_text`` is ``None``; instead, each selectable
      option becomes a row in ``result_alternatives`` with ``is_selected=True/False``.

    Columns in ``store_beat_results`` (one row per question answer):
        - ``id``               — Result ID (primary key).
        - ``event_id``         — FK to ``store_beat_events``.
        - ``question_name``    — Human-readable question label (cleaned).
        - ``question_type``    — Type of question (e.g. ``'multiplechoice'``, ``'text'``).
        - ``answer_text``      — Answer as text for non-MultipleChoice types (or None).
        - ``question_uuid``    — Stable UUID of the question template.
        - ``question_order``   — Display order of the question within its page.
        - ``page_title``       — Title of the page (section) this question belongs to.
        - ``page_order``       — Display order of the page within the activity.
        - ``page_path_order``  — Full hierarchical ordering path.
        - ``comment_text``     — Optional comment left by the agent (or None).
        - ``execution_date``   — When the visit was executed (UTC-aware timestamp).
        - ``finished_at``      — When the task was finished (UTC-aware timestamp).
        - ``extraction_date``  — Date this ETL ran (``YYYY-MM-DD``).
        - ``source_endpoint``  — Always ``'results'``.
        - ``etl_execution_id`` — UUID of this ETL run.

    Columns in ``result_alternatives`` (one row per selectable option, MultipleChoice only):
        - ``result_id``        — FK to ``store_beat_results``.
        - ``alternative_id``   — ID of this specific option.
        - ``name``             — Option label (cleaned).
        - ``accomplishment``   — Compliance label associated with this option (cleaned).
        - ``is_selected``      — Whether the agent selected this option (bool).
        - ``extraction_date``  — Date this ETL ran.
        - ``source_endpoint``  — Always ``'results'``.
        - ``etl_execution_id`` — UUID of this ETL run.

    Args:
        execution_id:    UUID identifying the ETL run (used to locate the raw file).
        extraction_date: Date the extraction ran (``YYYY-MM-DD``).

    Returns:
        Dictionary with two DataFrames::

            {
                "store_beat_results":  pd.DataFrame,
                "result_alternatives": pd.DataFrame,  # empty if no MultipleChoice results
            }
    """
    pages = _load_pages("results", execution_id, extraction_date)

    results_rows: list[dict] = []
    alt_rows: list[dict] = []

    for page in pages:
        for item in page.get("data", []):
            attrs = item.get("attributes", {})
            rels = item.get("relationships", {})

            result_id = item["id"]
            q_type = _clean(attrs.get("question_type"))
            raw_answer = attrs.get("answer")

            # answer split: text for non-MultipleChoice, None for MultipleChoice
            if q_type == "multiplechoice":
                answer_text = None
                selected_ids = set(raw_answer) if isinstance(raw_answer, list) else set()
            else:
                answer_text = (
                    _clean(str(raw_answer))
                    if raw_answer not in (None, [], "")
                    else None
                )
                selected_ids = set()

            # empty string comment → None
            raw_comment = (attrs.get("comment") or {}).get("text") or ""
            comment_text = _clean(raw_comment) if raw_comment else None

            execution_obj = attrs.get("execution") or {}
            event_id = (
                ((rels.get("store_beat_events") or {}).get("data") or {})
                .get("id")
            )

            page_path = attrs.get("page_path_order")

            results_rows.append({
                "id":               result_id,
                "event_id":         event_id,
                "question_name":    _clean(attrs.get("name")),
                "question_type":    q_type,
                "answer_text":      answer_text,
                "question_uuid":    attrs.get("question_uuid"),
                "question_order":   attrs.get("question_order"),
                "page_title":       _clean(attrs.get("page_title")),
                "page_order":       attrs.get("page_order"),
                "page_path_order":  str(page_path).strip() if page_path is not None else None,
                "comment_text":     comment_text,
                "execution_date":   execution_obj.get("execution_date"),
                "finished_at":      execution_obj.get("finished_at"),
                "extraction_date":  extraction_date,
                "source_endpoint":  "results",
                "etl_execution_id": execution_id,
            })

            # alternatives — only MultipleChoice records have them
            for alt in (attrs.get("alternatives") or {}).get("data", []):
                alt_attrs = alt.get("attributes", {})
                alt_rows.append({
                    "result_id":        result_id,
                    "alternative_id":   alt["id"],
                    "name":             _clean(alt_attrs.get("name")),
                    "accomplishment":   _clean(alt_attrs.get("accomplishment")),
                    "is_selected":      alt["id"] in selected_ids,
                    "extraction_date":  extraction_date,
                    "source_endpoint":  "results",
                    "etl_execution_id": execution_id,
                })

    df_results = pd.DataFrame(results_rows)
    df_results["execution_date"] = pd.to_datetime(
        df_results["execution_date"], utc=True, errors="coerce"
    )
    df_results["finished_at"] = pd.to_datetime(
        df_results["finished_at"], utc=True, errors="coerce"
    )

    _empty_alts = ["result_id", "alternative_id", "name", "accomplishment",
                   "is_selected", "extraction_date", "source_endpoint", "etl_execution_id"]

    df_alts = pd.DataFrame(alt_rows) if alt_rows else pd.DataFrame(columns=_empty_alts)

    logger.info(
        "transform_results | results=%d | alternatives=%d",
        len(df_results), len(df_alts),
    )
    return {
        "store_beat_results": df_results,
        "result_alternatives": df_alts,
    }


# ── events ─────────────────────────────────────────────────────────────────────


def transform_events(execution_id: str, extraction_date: str) -> pd.DataFrame:
    """Convert raw events JSON pages into a normalized DataFrame for the staging table.

    Store beat events represent completed field visits: a user visited a store
    and executed an activity (a checklist or questionnaire).  The event is the
    parent record; results are children linked by ``event_id``.

    The Frogmi API for events embeds related entities (store, user, activity)
    directly inside the ``attributes`` field of each record, rather than in the
    top-level ``relationships`` object.  This function extracts all of them.

    Columns produced (one row per event):
        - ``id``                    — Event ID (primary key).
        - ``frogmi_type``           — JSON:API type string (e.g. ``'store_beat_event'``).
        - ``store_beat``            — Name of the store beat template.
        - ``activity_id``           — ID of the activity executed.
        - ``activity_name``         — Name of the activity (cleaned).
        - ``store_id``              — ID of the store visited.
        - ``store_code``            — Store code (cleaned).
        - ``store_name``            — Store name (cleaned).
        - ``user_id``               — ID of the field agent who executed the visit.
        - ``user_name``             — Agent's first name (cleaned).
        - ``user_last_name``        — Agent's last name (cleaned).
        - ``user_email``            — Agent's email (cleaned + lowercased).
        - ``started_at``            — When the visit started (UTC-aware timestamp).
        - ``finished_at``           — When the visit finished (UTC-aware timestamp).
        - ``uploaded_at``           — When the visit was synced to the server (UTC).
        - ``frogmi_created_at``     — When the event was created in Frogmi (UTC).
        - ``geolocation_lat``       — GPS latitude where the visit was recorded.
        - ``geolocation_lon``       — GPS longitude where the visit was recorded.
        - ``results_related_link``  — API URL to fetch this event's results.
        - ``self_link``             — API URL for this event record.
        - ``extraction_date``       — Date this ETL ran (``YYYY-MM-DD``).
        - ``source_endpoint``       — Always ``'events'``.
        - ``etl_execution_id``      — UUID of this ETL run.

    Args:
        execution_id:    UUID identifying the ETL run (used to locate the raw file).
        extraction_date: Date the extraction ran (``YYYY-MM-DD``).

    Returns:
        pandas DataFrame with one row per event and the columns listed above.
        All four timestamp columns are timezone-aware (UTC); invalid timestamps become NaT.
    """
    pages = _load_pages("events", execution_id, extraction_date)
    rows = []

    for page in pages:
        for item in page.get("data", []):
            attrs = item.get("attributes", {})
            rels = item.get("relationships", {})

            # All related entities are embedded inside attributes, not in relationships.
            activity = attrs.get("activity") or {}
            store = attrs.get("store") or {}
            user = attrs.get("user") or {}
            # All timestamps are nested under attributes.date.
            date = attrs.get("date") or {}
            geo = attrs.get("geolocation") or {}
            # self link is at item level, not inside attributes.
            item_links = item.get("links") or {}
            results_link = (
                ((rels.get("store_beat_results") or {}).get("links") or {}).get("related")
            )

            rows.append({
                "id":                   item["id"],
                "frogmi_type":          item.get("type"),
                "store_beat":           attrs.get("store_beat"),
                "activity_id":          activity.get("id"),
                "activity_name":        _clean(activity.get("name")),
                "store_id":             store.get("id"),
                "store_code":           _clean(store.get("code")),
                "store_name":           _clean(store.get("name")),
                "user_id":              user.get("id"),
                "user_name":            _clean(user.get("name")),
                "user_last_name":       _clean(user.get("last_name")),
                "user_email":           _clean(user.get("email")),
                "started_at":           date.get("started_at"),
                "finished_at":          date.get("finished_at"),
                "uploaded_at":          date.get("uploaded_at"),
                "frogmi_created_at":    date.get("created_at"),
                "geolocation_lat":      geo.get("lat"),
                "geolocation_lon":      geo.get("lon"),
                "results_related_link": results_link,
                "self_link":            item_links.get("self"),
                "extraction_date":      extraction_date,
                "source_endpoint":      "events",
                "etl_execution_id":     execution_id,
            })

    df = pd.DataFrame(rows)
    for col in ("started_at", "finished_at", "uploaded_at", "frogmi_created_at"):
        df[col] = pd.to_datetime(df[col], utc=True, errors="coerce")

    logger.info("transform_events | rows=%d", len(df))
    return df
