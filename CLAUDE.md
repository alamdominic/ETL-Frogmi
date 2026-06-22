# ETL Frogmi — CLAUDE.md

## Project Overview
Extract Frogmi PDV audit data (API REST) → PostgreSQL RDS (AWS) → Power BI.
4 endpoints: `stores`, `users`, `store_beat_events`, `store_beat_results`.
ETL frequency: monthly. Deploy: Docker.

## Tech Stack
- Language: Python 3.13
- HTTP: `requests` (extraction), `httpx` (available)
- Data: `pandas` 3.x, `pydantic` 2.x
- DB ORM: `SQLAlchemy` 2.0 + `psycopg2-binary`
- Excel output: `openpyxl`
- Config: `python-dotenv`
- Retry: `tenacity` (available), manual backoff used in client

## Environment Variables
```
BASE_URL          # https://neo.frogmi.com
API_TOKEN         # Bearer token
UUID_COMPANY      # X-Company-UUID header
PER_PAGE          # default 100
REQUEST_TIMEOUT_SECONDS  # default 30
MAX_RETRIES       # default 3
DB_HOST / DB_PORT / DB_NAME / DB_USER / DB_PASSWORD
```
No sandbox — production API only.

## File Structure
```
app/
├── orchestrator.py          # main ETL entrypoint (all endpoints)
├── orchestrator_events.py   # events-only entrypoint
├── transform_and_load.py    # transform+load helper
├── log_config.py            # setup_logging()
├── date_utils.py            # parse_date(), validate_period()
├── extract/
│   ├── frogmi_client.py     # build_url(), fetch_page(), fetch_all()
│   ├── raw_storage.py       # save() raw JSON pages
│   └── exceptions.py        # FrogmiAPIError
├── transform/
│   └── transformer.py       # transform_stores/users/events/results()
├── load/
│   └── loader.py            # load_stores/users/events/results()
├── data_access/
│   ├── engine.py            # build_engine() → SQLAlchemy Engine
│   ├── postgres_config.py   # PostgreSQLConfig dataclass
│   ├── base/base_repository.py
│   ├── common/sql_repository.py
│   ├── config/sql_config.py
│   └── error/exceptions.py
├── notify/
│   └── email_notifier.py
└── docs/
    ├── ssd.md               # System Design Document
    ├── field_catalog.md
    ├── data_model_connections.md
    └── agents/claude_decisions/  # ADRs
```

## ETL Pipeline Flow
```
fetch_all() → save() raw JSON → transform_*() → load_*()
```
1. **Extract**: paginate API, collect all pages as `list[dict]`
2. **Save raw**: persist JSON to `raw_data/<endpoint>/<today>/<execution_id>.json`
3. **Transform**: normalize raw JSON → `pd.DataFrame`
4. **Load**: UPSERT into PostgreSQL schema `frogmi`

Each execution gets a unique `execution_id = str(uuid.uuid4())`.
Processing order (when running all): `stores → users → events → results`.

## Coding Conventions

### Style
- Type hints on all function signatures
- Google-style docstrings on public functions (Args / Returns / Raises / Example)
- `logging.getLogger(__name__)` per module — no `print()` except orchestrator status lines
- Module-level private constants: `_ALL_CAPS` with underscore prefix
- `load_dotenv()` at module top in files that read env vars

### API Client Rules
- Throttle: 1 req/sec between pages (`time.sleep(1)` in `fetch_all`)
- Retry: exponential backoff `2 ** attempt` seconds on codes `{429, 500, 502, 503, 504}`
- Max retries: `_MAX_RETRIES` (env-configurable, default 3)
- Auth headers built per-request via `_headers()` — never hardcoded

### Database Rules
- Schema: `frogmi` (all tables live here)
- PK: Frogmi `id` field (UUID string)
- DW integration key: `code` field on stores (e.g., `LZ0007`)
- Load strategy: UPSERT — idempotent, safe to re-run
- Each endpoint = independent transaction, full rollback on error
- Engine disposed in `finally` block — never leak connections

### Pagination
- `stores` / `users`: offset pagination (`per_page` param, follow `links.next`)
- `events` / `results`: scroll cursor (`scroll_id`), requires date filter `filters[period][from/to]`
- Date format for API: ISO 8601 with `-04:00` offset (`%Y-%m-%dT%H:%M:%S-04:00`)
- Date input to orchestrator: `DD/MM/YYYY`

## Running the ETL
```bash
# All endpoints, today as end date
python app/orchestrator.py 01/06/2026

# Explicit date range
python app/orchestrator.py 01/06/2026 22/06/2026

# Single endpoint
python app/orchestrator.py 01/06/2026 --endpoint stores
python app/orchestrator.py 01/06/2026 --endpoint users
python app/orchestrator.py 01/06/2026 --endpoint events
python app/orchestrator.py 01/06/2026 --endpoint results
```
Max historical window: 90 days (Frogmi API limit).

## ADRs (Decision Records)
- `ADR-002`: Extraction and orchestration approach
- `ADR-003`: Logical FK without DB constraint
