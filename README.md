# ETL Frogmi

> Automated data pipeline that extracts PDV audit data from the Frogmi REST API, transforms nested JSON into analytics-ready relational tables, and loads them into PostgreSQL on AWS — ready for Power BI consumption.

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-RDS_AWS-336791?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00?logo=sqlalchemy&logoColor=white)
![pandas](https://img.shields.io/badge/pandas-3.x-150458?logo=pandas&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)
![Power BI](https://img.shields.io/badge/Power_BI-analytics-F2C811?logo=powerbi&logoColor=black)

---

## What it does

Field agents perform store audits through the Frogmi mobile app. This pipeline extracts all that operational data — stores, users, field visit events, and questionnaire results — normalizes it, and persists it in a PostgreSQL data warehouse for monthly analytics reporting.

| Endpoint | API Path | Description | Pagination |
|---|---|---|---|
| `stores` | `GET /api/v3/stores` | Store catalog (code, name, geo, brand, zone) | Offset |
| `users` | `GET /api/v3/users` | Field agent directory | Offset |
| `store_beat_events` | `GET /api/v3/store_beat/events` | Completed field visits | Scroll cursor + date filter |
| `store_beat_results` | `GET /api/v3/store_beat/results` | Questionnaire answers per visit | Scroll cursor + date filter |

Base URL: `https://neo.frogmi.com`

---

## Architecture

```mermaid
flowchart TD
    A[Frogmi REST API\nneo.frogmi.com] -->|Bearer auth + Company UUID| B

    subgraph ETL Pipeline
        B[Extract\nfrogmi_client.py\nPaginate → Retry → Rate limit]
        B --> C[Raw Storage\nraw_storage.py\nJSON on disk per run]
        C --> D[Transform\ntransformer.py\nFlatten JSON → DataFrame]
        D --> E[Load\nloader.py\nINSERT ON CONFLICT DO NOTHING]
    end

    E --> F[(PostgreSQL\nAWS RDS\nschema: frogmi)]
    F --> G[Power BI\nAnalytics]
```

### Execution order

```mermaid
flowchart LR
    S[stores] --> U[users]
    U --> EV[store_beat_events]
    EV --> R[store_beat_results]
    R --> RA[result_alternatives]
```

> Catalog entities first (no FK deps), then transactional entities in FK-safe order.

---

## Data Model

```mermaid
erDiagram
    stores {
        uuid id PK
        string code
        string name
        bool active
        string full_address
        float latitude
        float longitude
        uuid brand_id
        uuid zone_id
    }

    users {
        uuid id PK
        string name
        string last_name
        string email
        bool active
        string role
    }

    store_beat_events {
        uuid id PK
        uuid store_id "logical FK"
        uuid user_id "logical FK"
        string store_code
        string activity_name
        timestamp started_at
        timestamp finished_at
        float geolocation_lat
        float geolocation_lon
    }

    store_beat_results {
        uuid id PK
        uuid event_id "logical FK"
        string question_name
        string question_type
        string answer_text
        timestamp execution_date
    }

    result_alternatives {
        uuid result_id FK
        uuid alternative_id PK
        string name
        string accomplishment
        bool is_selected
    }

    stores ||--o{ store_beat_events : "visited"
    users ||--o{ store_beat_events : "executed by"
    store_beat_events ||--o{ store_beat_results : "has answers"
    store_beat_results ||--o{ result_alternatives : "has options"
```

> **Logical FKs:** `store_beat_events → stores/users` and `store_beat_results → events` have no physical DB constraints — extraction windows may differ across endpoints. Only `result_alternatives → store_beat_results` is a physical FK. See [ADR-003](app/docs/agents/claude_decisions/ADR-003-fk-logicas-sin-constraint.md).

---

## Tech Stack

| Layer | Technology | Purpose |
|---|---|---|
| Language | Python 3.13 | Core runtime |
| HTTP client | `requests` | API extraction |
| Data processing | `pandas` 3.x | DataFrame transforms |
| Validation | `pydantic` 2.x | Config validation |
| ORM / DB | `SQLAlchemy` 2.0 + `psycopg2-binary` | PostgreSQL UPSERT |
| Config | `python-dotenv` | Environment variables |
| Logging | `TimedRotatingFileHandler` | Rotating daily logs |
| Infrastructure | AWS RDS PostgreSQL | Data warehouse |
| Visualization | Power BI | Analytics |
| Container | Docker | Deployment |

---

## Project Structure

```
ETL_FROGMI/
├── app/
│   ├── orchestrator.py          # Main entrypoint — all endpoints
│   ├── orchestrator_events.py   # Events-only entrypoint
│   ├── transform_and_load.py    # Transform+load helper
│   ├── log_config.py            # Centralized logging setup (rotating, 30 days)
│   ├── date_utils.py            # CLI date parsing and validation
│   │
│   ├── extract/
│   │   ├── frogmi_client.py     # build_url() / fetch_page() / fetch_all()
│   │   ├── raw_storage.py       # Persist raw JSON pages to disk
│   │   └── exceptions.py        # FrogmiAPIError
│   │
│   ├── transform/
│   │   └── transformer.py       # transform_stores/users/events/results()
│   │
│   ├── load/
│   │   └── loader.py            # load_stores/users/events/results() → UPSERT
│   │
│   ├── data_access/
│   │   ├── engine.py            # build_engine() → SQLAlchemy Engine
│   │   ├── postgres_config.py   # PostgreSQLConfig dataclass
│   │   ├── base/base_repository.py
│   │   └── common/sql_repository.py
│   │
│   ├── notify/
│   │   └── email_notifier.py    # Alerting (stub)
│   │
│   └── docs/
│       ├── ssd.md               # System Design Document
│       ├── field_catalog.md     # Field-level catalog
│       ├── data_model_connections.md
│       └── agents/claude_decisions/
│           ├── ADR-002-extraccion-y-orquestacion.md
│           └── ADR-003-fk-logicas-sin-constraint.md
│
├── raw_data/                    # Raw JSON snapshots (gitignored)
│   └── <endpoint>/<YYYY-MM-DD>/<execution_id>.json
│
├── logs/                        # Rotating daily logs (gitignored)
│   └── etl_frogmi.log
│
├── sql/                         # DDL scripts
├── requirements.txt
└── README.md
```

---

## Quick Start

### 1. Clone and install

```bash
git clone <repo-url>
cd ETL_FROGMI
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
```

### 2. Configure environment

Create `.env` in the project root:

```env
BASE_URL=https://neo.frogmi.com
API_TOKEN=your_bearer_token_here
UUID_COMPANY=your_company_uuid_here
PER_PAGE=100
REQUEST_TIMEOUT_SECONDS=30
MAX_RETRIES=3

POSTGRES_HOST=your-rds-host.amazonaws.com
POSTGRES_PORT=5432
POSTGRES_DATABASE=your_database
POSTGRES_USER=your_user
POSTGRES_PASSWORD=your_password
```

### 3. Run the pipeline

```bash
# All 4 endpoints — period: 01/06/2026 → today
python app/orchestrator.py 01/06/2026

# Explicit date range
python app/orchestrator.py 01/06/2026 22/06/2026

# Single endpoint
python app/orchestrator.py 01/06/2026 --endpoint stores
python app/orchestrator.py 01/06/2026 --endpoint users
python app/orchestrator.py 01/06/2026 --endpoint events
python app/orchestrator.py 01/06/2026 --endpoint results
```

> **Date format:** `DD/MM/YYYY`. Max historical window: **90 days** (Frogmi API limit).

---

## Pipeline Internals

### Extraction

- Paginates all pages via `fetch_all()`, following `links.next` until exhausted
- Rate-limited: 1 req/sec between pages
- Retry with exponential backoff (`2^attempt` seconds) on HTTP `429, 500, 502, 503, 504`
- Max retries: configurable via `MAX_RETRIES` (default 3)
- Auth headers built per-request — never hardcoded

### Raw Storage

Each run persists raw API responses before transformation:

```
raw_data/<endpoint>/<YYYY-MM-DD>/<execution_id>.json
```

Enables re-running transform/load without hitting the API again. Each execution gets a unique UUID (`execution_id`) for full traceability.

### Transform

- Flattens nested JSON:API structure → flat `pd.DataFrame`
- All string fields normalized: `strip()` + `lower()`
- Timestamps parsed as UTC-aware `datetime64`
- `results` endpoint produces **two** DataFrames: `store_beat_results` + `result_alternatives`
- MultipleChoice answers split: UUIDs expand into `result_alternatives` rows with `is_selected` flag

### Load

- Strategy: `INSERT … ON CONFLICT DO NOTHING` — idempotent, safe to re-run
- No temp tables needed — direct insert via `pandas.to_sql()` with custom method
- Each endpoint = independent transaction; full rollback on error
- Engine always disposed in `finally` — no connection leaks

---

## Observability

| Signal | Where |
|---|---|
| Structured logs | `logs/etl_frogmi.log` (rotating, 30-day retention) |
| Console output | stdout per run with extracted / loaded row counts |
| Execution ID | UUID written to every DB row for end-to-end traceability |
| Raw snapshots | `raw_data/` — full API response preserved per run |

Log format:
```
2026-06-22 12:34:56,789  INFO      app.orchestrator — ETL start | execution_id=abc123 | period=01/06/2026 -> 22/06/2026 | endpoint=all
2026-06-22 12:35:01,123  INFO      app.extract.frogmi_client — fetch_all complete — 3 pages | 146 records
2026-06-22 12:35:02,456  INFO      app.load.loader — load_stores | rows=146
```

---

## Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Pagination strategy | `links.next` cursor | Native to Frogmi JSON:API |
| Load strategy | `INSERT ON CONFLICT DO NOTHING` | Idempotent — safe re-runs, no temp tables |
| FK strategy | Logical only (no DB constraints) | Extraction windows differ across endpoints — physical FKs would cause constraint violations |
| Raw storage | JSON on disk per run | Full auditability, re-processable without API |
| Date input | `DD/MM/YYYY` | CLI ergonomics for the ops team |

See full ADRs: [ADR-002](app/docs/agents/claude_decisions/ADR-002-extraccion-y-orquestacion.md) · [ADR-003](app/docs/agents/claude_decisions/ADR-003-fk-logicas-sin-constraint.md)

---

## Database Schema

All tables live in the `frogmi` PostgreSQL schema.

| Table | PK | Rows (typical) |
|---|---|---|
| `frogmi.stores` | `id` (UUID) | ~146 |
| `frogmi.users` | `id` (UUID) | ~39 |
| `frogmi.store_beat_events` | `id` (UUID) | varies by period |
| `frogmi.store_beat_results` | `id` (UUID) | varies by period |
| `frogmi.result_alternatives` | `(result_id, alternative_id)` | varies |

DDL scripts: [`sql/`](sql/)

---

## License

Internal project — Lazarza. Not for public distribution.
