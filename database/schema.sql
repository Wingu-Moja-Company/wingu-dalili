-- Wingu Dalili — PostgreSQL + PostGIS schema
-- Run once on a fresh database: psql -d kiliclinic -f schema.sql

CREATE EXTENSION IF NOT EXISTS postgis;

-- Daily climate observations
CREATE TABLE IF NOT EXISTS climate_observations (
    id SERIAL PRIMARY KEY,
    observed_date DATE NOT NULL,
    latitude DECIMAL(9,6),
    longitude DECIMAL(9,6),
    rainfall_mm DECIMAL(6,2),
    temp_max_c DECIMAL(5,2),
    humidity_pct DECIMAL(5,2),
    windspeed_kmh DECIMAL(6,2),
    source VARCHAR(50),  -- 'open_meteo' | 'kenya_met'
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (observed_date, source)
);

-- Computed features (one row per day after feature_builder runs)
CREATE TABLE IF NOT EXISTS daily_features (
    id SERIAL PRIMARY KEY,
    feature_date DATE NOT NULL UNIQUE,
    rain_7d_sum DECIMAL(8,2),
    rain_14d_sum DECIMAL(8,2),
    temp_anomaly DECIMAL(5,2),
    humidity_7d_mean DECIMAL(5,2),
    rain_lag7 DECIMAL(6,2),
    rain_lag14 DECIMAL(6,2),
    cases_lag7 INTEGER,
    month_sin DECIMAL(8,6),
    month_cos DECIMAL(8,6),
    flood_flag BOOLEAN,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Disease case counts (from DHIS2 + Khairat registers)
CREATE TABLE IF NOT EXISTS disease_cases (
    id SERIAL PRIMARY KEY,
    case_date DATE NOT NULL,
    facility_id VARCHAR(100),
    disease VARCHAR(50),  -- 'malaria'
    case_count INTEGER,
    source VARCHAR(50),   -- 'dhis2' | 'khairat_register'
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Model predictions (one row per model run)
CREATE TABLE IF NOT EXISTS predictions (
    id SERIAL PRIMARY KEY,
    prediction_date DATE NOT NULL,
    model_version VARCHAR(50),
    disease VARCHAR(50),
    risk_score INTEGER CHECK (risk_score BETWEEN 0 AND 100),
    surge_predicted BOOLEAN,
    forecast_window_days INTEGER DEFAULT 7,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (prediction_date, disease)
);

-- Alert log (all fired alerts, for audit + UNICEF reporting)
CREATE TABLE IF NOT EXISTS alert_log (
    id SERIAL PRIMARY KEY,
    alert_timestamp TIMESTAMPTZ DEFAULT NOW(),
    disease VARCHAR(50),
    risk_score INTEGER,
    threshold_used INTEGER,
    sms_sent BOOLEAN,
    sms_recipients TEXT[],
    dashboard_flagged BOOLEAN,
    chw_tasks_created INTEGER,
    acknowledged_by VARCHAR(200),
    acknowledged_at TIMESTAMPTZ,
    notes TEXT
);

-- CHW visit log (publicly exposed real-time data — UNICEF requirement)
CREATE TABLE IF NOT EXISTS chw_visits (
    id SERIAL PRIMARY KEY,
    visit_timestamp TIMESTAMPTZ DEFAULT NOW(),
    chw_id VARCHAR(100),
    household_gps GEOGRAPHY(POINT, 4326),
    alert_id INTEGER REFERENCES alert_log(id),
    children_screened INTEGER,
    referrals_made INTEGER,
    bednets_distributed INTEGER,
    visit_notes TEXT,
    synced_at TIMESTAMPTZ  -- NULL if still queued offline
);

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_climate_obs_date ON climate_observations (observed_date);
CREATE INDEX IF NOT EXISTS idx_disease_cases_date ON disease_cases (case_date, disease);
CREATE INDEX IF NOT EXISTS idx_predictions_date ON predictions (prediction_date, disease);
CREATE INDEX IF NOT EXISTS idx_alert_log_timestamp ON alert_log (alert_timestamp);
CREATE INDEX IF NOT EXISTS idx_chw_visits_timestamp ON chw_visits (visit_timestamp);
