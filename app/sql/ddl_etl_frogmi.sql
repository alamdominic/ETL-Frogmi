CREATE SCHEMA IF NOT EXISTS etl_execution_aws;

CREATE TABLE IF NOT EXISTS etl_execution_aws.etl_frogmi (
    execution_id VARCHAR(50),
    etl_version VARCHAR(50),
    execution_type VARCHAR(20),
    source_file TEXT,
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ,
    duration_seconds INTEGER,
    records_extracted INTEGER NOT NULL DEFAULT 0,
    records_loaded INTEGER NOT NULL DEFAULT 0,
    records_rejected INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(30) NOT NULL,
    error_message TEXT,
    error_stacktrace TEXT,
    request_id VARCHAR(100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

GRANT SELECT, INSERT, UPDATE
    ON TABLE etl_execution_aws.etl_frogmi TO ingdatos;

CREATE INDEX IF NOT EXISTS idx_etl_frogmi_start_time
    ON etl_execution_aws.etl_frogmi (start_time DESC);
