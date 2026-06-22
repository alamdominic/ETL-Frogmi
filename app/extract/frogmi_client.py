"""Extraction layer — Frogmi API client.

Three distinct responsibilities (per SDD architecture):
  1. build_url   — assemble full endpoint URL with pagination/filter params
  2. fetch_page  — single HTTP GET with retry + backoff
  3. fetch_all   — paginator that follows links.next until exhausted
"""

import logging
import os
import time

import requests
from dotenv import load_dotenv

from extract.exceptions import FrogmiAPIError

load_dotenv()

_BASE_URL: str = os.environ["BASE_URL"]
_API_TOKEN: str = os.environ["API_TOKEN"]
_UUID_COMPANY: str = os.environ["UUID_COMPANY"]
_PER_PAGE: int = int(os.getenv("PER_PAGE", "100"))
_TIMEOUT: int = int(os.getenv("REQUEST_TIMEOUT_SECONDS", "30"))
_MAX_RETRIES: int = int(os.getenv("MAX_RETRIES", "3"))
_RETRY_CODES: frozenset = frozenset({429, 500, 502, 503, 504})

logger = logging.getLogger(__name__)

_ENDPOINT_PATHS: dict[str, str] = {
    "stores": "/api/v3/stores",
    "results": "/api/v3/store_beat/results",
    "users": "/api/v3/users",
    "events": "/api/v3/store_beat/events",
}


# ── 1. URL builder ─────────────────────────────────────────────────────────────


def build_url(
    endpoint: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """Assemble the first-page URL for a given API endpoint.

    Each endpoint has a different path and different required parameters.
    Endpoints that return historical data (``results``, ``events``) require a
    date range so the API knows which period to query.  Catalog endpoints
    (``stores``, ``users``) return all records without a date filter.

    The URL always includes pagination params so every call starts at page 1
    with the configured page size.

    Args:
        endpoint:  Name of the resource to fetch.
                   Accepted values: ``'stores'``, ``'results'``,
                   ``'users'``, ``'events'``.
        date_from: ISO 8601 datetime string for the start of the period
                   (e.g. ``'2026-01-01T00:00:00-04:00'``).
                   Required for ``'results'`` and ``'events'``.
        date_to:   ISO 8601 datetime string for the end of the period.
                   Required for ``'results'`` and ``'events'``.

    Returns:
        Full URL string ready to be passed to ``fetch_page()`` or ``fetch_all()``.

    Raises:
        KeyError: If ``endpoint`` is not registered in ``_ENDPOINT_PATHS``.
        ValueError: If ``'results'`` or ``'events'`` is requested without
                    both ``date_from`` and ``date_to``.

    Example:
        >>> url = build_url("stores")
        >>> url = build_url("events", "2026-06-01T00:00:00-04:00", "2026-06-22T00:00:00-04:00")
    """
    path = _ENDPOINT_PATHS[endpoint]

    if endpoint in ("results", "events"):
        if not (date_from and date_to):
            raise ValueError(f"'{endpoint}' endpoint requires date_from and date_to")
        url = (
            f"{_BASE_URL}{path}"
            f"?filters[period][from]={date_from}"
            f"&filters[period][to]={date_to}"
            f"&pagination[page]=1"
            f"&pagination[per_page]={_PER_PAGE}"
        )
    else:
        url = f"{_BASE_URL}{path}?per_page={_PER_PAGE}"

    return url


# ── 2. Single-page fetcher ─────────────────────────────────────────────────────


def _headers() -> dict[str, str]:
    """Build the HTTP headers required by every Frogmi API request.

    The Frogmi API uses Bearer token authentication plus a company UUID header
    to scope all responses to the correct organization.

    Returns:
        Dictionary with three required headers:
        - ``Authorization``: Bearer token for authentication.
        - ``X-Company-UUID``: Identifies which company's data to return.
        - ``Content-Type``: Signals that we expect JSON.
    """
    return {
        "Authorization": f"Bearer {_API_TOKEN}",
        "X-Company-UUID": _UUID_COMPANY,
        "Content-Type": "application/json",
    }


def fetch_page(url: str) -> dict:
    """Fetch a single page from the Frogmi API, retrying on transient failures.

    Makes an HTTP GET request to the given URL.  If the server responds with
    a retriable error code (429 Too Many Requests, 5xx server errors), the
    function waits with exponential backoff and tries again — up to
    ``_MAX_RETRIES`` times.  Permanent client-side errors (4xx except 429)
    are raised immediately without retrying.

    Exponential backoff formula: ``2 ** attempt`` seconds
    (2 s → 4 s → 8 s … depending on ``_MAX_RETRIES``).

    Args:
        url: Fully qualified URL including all query parameters,
             as produced by ``build_url()``.

    Returns:
        Parsed JSON response body as a Python dictionary.
        Typically contains keys: ``'data'``, ``'links'``, ``'meta'``.

    Raises:
        FrogmiAPIError: If the server returns a non-retriable HTTP error
                        or if all retry attempts fail with an HTTP error.
        RuntimeError:   If ``_MAX_RETRIES`` attempts are exhausted without
                        a successful response (unlikely — usually a
                        ``FrogmiAPIError`` is raised first).

    Example:
        >>> page = fetch_page("https://api.frogmi.com/api/v3/stores?per_page=100")
        >>> records = page["data"]
    """
    for attempt in range(1, _MAX_RETRIES + 1):
        response = requests.get(url, headers=_headers(), timeout=_TIMEOUT)

        if response.status_code == 200:
            return response.json()

        if response.status_code in _RETRY_CODES and attempt < _MAX_RETRIES:
            wait = 2**attempt
            logger.warning(
                "HTTP %s on attempt %d/%d — retrying in %ds | url=%s",
                response.status_code,
                attempt,
                _MAX_RETRIES,
                wait,
                url,
            )
            time.sleep(wait)
            continue

        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise FrogmiAPIError(
                status_code=response.status_code,
                url=url,
                body=response.text,
                cause=exc,
            ) from exc

    raise RuntimeError(f"Exhausted {_MAX_RETRIES} retries for: {url}")


# ── 3. Paginator ───────────────────────────────────────────────────────────────


def fetch_all(initial_url: str) -> list[dict]:
    """Download every page of results for an endpoint, following pagination links.

    The Frogmi API uses cursor-based pagination: each response contains a
    ``links.next`` field with the URL of the next page.  This function
    fetches page 1, reads ``links.next``, fetches page 2, and continues
    until ``links.next`` is ``null`` (i.e. the last page has been reached).

    A 1-second pause is inserted between consecutive requests to avoid
    hitting the API's rate limit (exact limit unknown).

    Args:
        initial_url: First-page URL built by ``build_url()``.

    Returns:
        Ordered list of raw page dictionaries.  Each element is the full
        JSON response for one page, including ``'data'``, ``'links'``,
        and ``'meta'`` keys.  Pass this list directly to ``raw_storage.save()``
        or to a transformer function.

    Example:
        >>> url = build_url("stores")
        >>> pages = fetch_all(url)
        >>> all_records = [record for page in pages for record in page["data"]]
    """
    pages: list[dict] = []
    url: str | None = initial_url
    page_num = 0

    while url:
        page_num += 1
        logger.debug("Fetching page %d | url=%s", page_num, url)

        page = fetch_page(url)
        pages.append(page)

        url = page.get("links", {}).get("next")
        if url:
            time.sleep(1)

    total_records = sum(len(p.get("data", [])) for p in pages)
    logger.info("fetch_all complete — %d pages | %d records | url=%s", page_num, total_records, initial_url)
    return pages