CREATE SCHEMA IF NOT EXISTS frogmi;

GRANT USAGE ON SCHEMA frogmi TO USER_NAME;

GRANT
SELECT, INSERT,
UPDATE, DELETE ON ALL TABLES IN SCHEMA frogmi TO USER_NAME;

CREATE TABLE IF NOT EXISTS frogmi.stores (
    id UUID PRIMARY KEY,
    code VARCHAR(100) NOT NULL,
    name TEXT NOT NULL,
    active BOOLEAN NOT NULL,
    full_address TEXT,
    latitude NUMERIC(10, 7),
    longitude NUMERIC(10, 7),
    frogmi_created_at TIMESTAMPTZ,
    brand_id UUID,
    zone_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    extraction_date DATE NOT NULL,
    source_endpoint VARCHAR(255) NOT NULL,
    etl_execution_id UUID NOT NULL,
    CONSTRAINT uq_stores_code UNIQUE (code)
);

GRANT
SELECT, INSERT,
UPDATE, DELETE ON TABLE frogmi.stores TO USER_NAME;

CREATE TABLE IF NOT EXISTS frogmi.users (
    id UUID PRIMARY KEY,
    name VARCHAR NOT NULL,
    last_name VARCHAR NOT NULL,
    email VARCHAR NOT NULL,
    active BOOLEAN NOT NULL,
    role VARCHAR NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    extraction_date DATE NOT NULL,
    source_endpoint VARCHAR(255) NOT NULL,
    etl_execution_id UUID NOT NULL
);

GRANT
SELECT, INSERT,
UPDATE, DELETE ON TABLE frogmi.users TO USER_NAME;

CREATE TABLE IF NOT EXISTS frogmi.store_beat_results (
    id UUID PRIMARY KEY,
    event_id UUID NOT NULL,
    question_name TEXT,
    question_type VARCHAR(100),
    answer_text TEXT NULL,
    question_uuid UUID,
    question_order INTEGER,
    page_title TEXT,
    page_order INTEGER,
    page_path_order VARCHAR(100),
    comment_text TEXT NULL,
    execution_date TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    extraction_date DATE NOT NULL,
    source_endpoint VARCHAR(255) NOT NULL,
    etl_execution_id UUID NOT NULL
    -- FK lógica: event_id → frogmi.store_beat_events.id
    -- Sin constraint físico — endpoints independientes. Ver ADR-003.
);

GRANT
SELECT, INSERT,
UPDATE, DELETE ON TABLE frogmi.store_beat_results TO USER_NAME;

CREATE TABLE IF NOT EXISTS frogmi.result_alternatives (
    result_id UUID NOT NULL,
    alternative_id UUID NOT NULL,
    name TEXT,
    accomplishment VARCHAR(100),
    is_selected BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    extraction_date DATE NOT NULL,
    source_endpoint VARCHAR(255) NOT NULL,
    etl_execution_id UUID NOT NULL,
    PRIMARY KEY (result_id, alternative_id),
    CONSTRAINT fk_result_alternatives_result FOREIGN KEY (result_id) REFERENCES frogmi.store_beat_results (id)
);

GRANT
SELECT, INSERT,
UPDATE, DELETE ON TABLE frogmi.result_alternatives TO USER_NAME;

CREATE TABLE IF NOT EXISTS frogmi.etl_executions (
    execution_id UUID NOT NULL,
    endpoint VARCHAR(255) NOT NULL,
    source_file TEXT,
    start_time TIMESTAMPTZ,
    end_time TIMESTAMPTZ,
    records_extracted INTEGER NOT NULL DEFAULT 0,
    records_loaded INTEGER NOT NULL DEFAULT 0,
    records_rejected INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(50) NOT NULL,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (execution_id, endpoint)
);

GRANT
SELECT, INSERT,
UPDATE, DELETE ON TABLE frogmi.etl_executions TO USER_NAME;

-- store_beat_events: implementado en 2026-06-22.
-- NOTA DE DISEÑO: store_id tiene una relación lógica de FK con frogmi.stores(id),
-- pero el constraint no se declara en el DDL intencionalmente.
-- Motivo: el endpoint /api/v3/store_beat/events puede referenciar stores inactivas
-- o stores que no están presentes en la extracción del día, lo que causaría FK
-- violations en el INSERT. La integridad referencial se valida a nivel analítico
-- (Power BI / consultas SQL), no a nivel de constraint de base de datos.
-- Relaciones lógicas documentadas en app/docs/data_model_connections.md.
CREATE TABLE IF NOT EXISTS frogmi.store_beat_events (
    id UUID PRIMARY KEY,
    frogmi_type VARCHAR(100) NOT NULL,
    store_beat NUMERIC(8, 2),
    activity_id UUID,
    activity_name TEXT,
    store_id UUID NOT NULL,
    store_code VARCHAR(100),
    store_name TEXT,
    user_id UUID,
    user_name TEXT,
    user_last_name TEXT,
    user_email TEXT,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    uploaded_at TIMESTAMPTZ,
    frogmi_created_at TIMESTAMPTZ,
    geolocation_lat NUMERIC(10, 7),
    geolocation_lon NUMERIC(10, 7),
    results_related_link TEXT,
    self_link TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    extraction_date DATE NOT NULL,
    source_endpoint VARCHAR(255) NOT NULL,
    etl_execution_id UUID NOT NULL
);

GRANT
SELECT, INSERT,
UPDATE, DELETE ON TABLE frogmi.store_beat_events TO USER_NAME;