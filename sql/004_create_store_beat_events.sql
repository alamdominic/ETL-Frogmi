-- DDL: frogmi.store_beat_events
-- Endpoint: /api/v3/store_beat/events
-- Implementado: 2026-06-22
--
-- Relaciones lógicas (sin constraint físico — ver ADR-003):
--   store_id  → frogmi.stores.id
--   user_id   → frogmi.users.id
--
-- Motivo de no tener FK constraints: el endpoint puede referenciar stores/users
-- que no están presentes en la extracción del mismo período (stores inactivas,
-- ventanas de extracción distintas). Ver ADR-003-fk-logicas-sin-constraint.md.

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