-- ETL Frogmi - indexes

-- frogmi.stores
CREATE INDEX IF NOT EXISTS idx_stores_brand_id
    ON frogmi.stores (brand_id);

CREATE INDEX IF NOT EXISTS idx_stores_zone_id
    ON frogmi.stores (zone_id);

-- frogmi.users
CREATE INDEX IF NOT EXISTS idx_users_email
    ON frogmi.users (email);

-- frogmi.store_beat_events
CREATE INDEX IF NOT EXISTS idx_store_beat_events_store_id
    ON frogmi.store_beat_events (store_id);

CREATE INDEX IF NOT EXISTS idx_store_beat_events_store_code
    ON frogmi.store_beat_events (store_code);

CREATE INDEX IF NOT EXISTS idx_store_beat_events_user_id
    ON frogmi.store_beat_events (user_id);

CREATE INDEX IF NOT EXISTS idx_store_beat_events_activity_id
    ON frogmi.store_beat_events (activity_id);

CREATE INDEX IF NOT EXISTS idx_store_beat_events_started_at
    ON frogmi.store_beat_events (started_at);

-- frogmi.store_beat_results
CREATE INDEX IF NOT EXISTS idx_store_beat_results_event_id
    ON frogmi.store_beat_results (event_id);

CREATE INDEX IF NOT EXISTS idx_store_beat_results_question_uuid
    ON frogmi.store_beat_results (question_uuid);

CREATE INDEX IF NOT EXISTS idx_store_beat_results_question_type
    ON frogmi.store_beat_results (question_type);

CREATE INDEX IF NOT EXISTS idx_store_beat_results_execution_date
    ON frogmi.store_beat_results (execution_date);

-- frogmi.result_alternatives
CREATE INDEX IF NOT EXISTS idx_result_alternatives_alternative_id
    ON frogmi.result_alternatives (alternative_id);

-- frogmi.etl_executions
CREATE INDEX IF NOT EXISTS idx_etl_executions_status
    ON frogmi.etl_executions (status);
