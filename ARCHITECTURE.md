# Wingu Dalili — Technical Architecture

> **Project:** Climate-triggered disease early warning system for Khairat Hospital, Kilifi County, Kenya
> **Licence:** MIT (all components)
> **UNICEF Venture Fund track:** Healthcare readiness + early warning
> **Deadline:** UNICEF EOI submission by 17 May 2026

---

## Overview

Wingu Dalili ("weather signal" in Swahili) is an open-source, AI-powered early warning system that predicts malaria and cholera surges in Kilifi County 7–14 days in advance by correlating climate data (rainfall, temperature, humidity) with historical disease case counts. When predicted risk exceeds a configurable threshold, the system automatically alerts Khairat Hospital clinical staff via SMS and dashboard, and dispatches tasks to community health workers (CHWs) via a mobile PWA.

### Core value proposition
- Gives Khairat Hospital 7–14 days advance notice of disease surges
- Allows early procurement of artemether-lumefantrine (AL) stock and staffing adjustments
- Enables CHW community outreach before a surge peaks
- Generates publicly exposed, real-time, measurable child health data (UNICEF requirement)

---

## System Architecture

The system is divided into three layers: data ingestion, processing/ML core, and output/alerting.

```
┌─────────────────────────────────────────────────────────────────┐
│  LAYER 1 — DATA SOURCES                                         │
│  Open-Meteo API │ Kenya Met Dept │ DHIS2 (Kenya MOH)           │
└──────────────────────────┬──────────────────────────────────────┘
                           │ raw climate + case data
┌──────────────────────────▼──────────────────────────────────────┐
│  LAYER 2 — PROCESSING & ML CORE                                 │
│  Ingestion service → Feature engineering → ML models            │
│  PostgreSQL + PostGIS database │ FastAPI REST layer             │
└──────────────────────────┬──────────────────────────────────────┘
                           │ risk scores + alerts
┌──────────────────────────▼──────────────────────────────────────┐
│  LAYER 3 — ALERTS & DASHBOARD                                   │
│  SMS (Africa's Talking) │ Streamlit dashboard │ CHW PWA         │
└─────────────────────────────────────────────────────────────────┘
```

---

## Repository Structure

```
wingu_dalili/
├── ARCHITECTURE.md               ← this file
├── LICENSE                       ← MIT
├── docker-compose.yml            ← runs the full stack locally
├── .env.example
│
├── ingestion/                    ← Layer 1: data collection
│   ├── open_meteo_client.py      ← pulls weather data via Open-Meteo API (BUILT ✓)
│   ├── kenya_met_client.py       ← pulls Kenya Met Dept data (stub)
│   ├── dhis2_client.py           ← pulls historical case counts from DHIS2 (stub)
│   ├── scheduler.py              ← daily pipeline runner: ingest→features→predict→alert (BUILT ✓)
│   └── requirements.txt
│
├── processing/                   ← Layer 2a: feature engineering
│   ├── feature_builder.py        ← computes rolling stats, lag features (BUILT ✓)
│   ├── normaliser.py             ← scales features for model input (stub)
│   └── requirements.txt
│
├── models/                       ← Layer 2b: ML models
│   ├── malaria_model.py          ← RandomForest model definition + save/load (BUILT ✓)
│   ├── cholera_model.py          ← RandomForest for cholera (stub)
│   ├── trainer.py                ← training pipeline with TimeSeriesSplit CV (BUILT ✓)
│   ├── predictor.py              ← daily inference runner (BUILT ✓)
│   ├── evaluate.py               ← model evaluation + confusion matrix (BUILT ✓)
│   ├── saved/                    ← serialised model files (.joblib)
│   │   ├── malaria_model.joblib  ← trained model (BUILT ✓)
│   │   └── malaria_model_meta.joblib ← training metadata + CV metrics
│   └── requirements.txt
│
├── api/                          ← Layer 2c: REST API
│   ├── main.py                   ← FastAPI app entrypoint (BUILT ✓)
│   ├── routes/
│   │   ├── predictions.py        ← GET /predictions/current, /history, /public/metrics (BUILT ✓)
│   │   ├── alerts.py             ← GET /alerts, POST /alerts/{id}/acknowledge (BUILT ✓)
│   │   └── health.py             ← GET /health (BUILT ✓)
│   ├── schemas.py                ← Pydantic request/response models (BUILT ✓)
│   ├── db.py                     ← SQLAlchemy database connection (BUILT ✓)
│   └── requirements.txt
│
├── alerts/                       ← Layer 3a: SMS alerting
│   ├── sms_sender.py             ← Africa's Talking integration + dry-run mode (BUILT ✓)
│   ├── alert_engine.py           ← threshold logic + rate limiting + alert log (BUILT ✓)
│   ├── templates/
│   │   ├── malaria_en.txt        ← English SMS template (BUILT ✓)
│   │   └── malaria_sw.txt        ← Swahili SMS template (BUILT ✓)
│   └── requirements.txt
│
├── dashboard/                    ← Layer 3b: operational dashboard
│   ├── app.py                    ← Streamlit dashboard (BUILT ✓)
│   ├── superset_config.py        ← Apache Superset config (future production use)
│   └── dashboards/               ← exported Superset dashboard JSON (future)
│
├── chw-app/                      ← Layer 3c: CHW mobile PWA (Week 4)
│   ├── public/
│   ├── src/
│   │   ├── App.jsx
│   │   ├── components/
│   │   │   ├── AlertBanner.jsx   ← shows active surge warnings
│   │   │   ├── TaskList.jsx      ← lists assigned community visits
│   │   │   └── VisitLogger.jsx   ← logs completed visits (works offline)
│   │   ├── services/
│   │   │   ├── api.js            ← calls FastAPI backend
│   │   │   └── offlineQueue.js   ← queues visits when offline, syncs later
│   │   └── sw.js                 ← service worker for offline caching
│   ├── package.json
│   └── vite.config.js
│
├── database/
│   ├── schema.sql                ← full database schema (BUILT ✓)
│   ├── migrations/               ← Alembic migration files
│   └── seed_data/
│       └── generate_malaria_cases.py  ← synthetic case data generator (BUILT ✓)
│
└── tests/
    ├── test_ingestion.py         ← unit tests for open_meteo_client (BUILT ✓)
    ├── test_feature_builder.py   ← (stub)
    ├── test_models.py            ← (stub)
    ├── test_api.py               ← (stub)
    └── test_alert_engine.py      ← (stub)
```

---

## Build Status

| Component | Status | Notes |
|---|---|---|
| Open-Meteo ingestion client | **DONE** | Forecast + archive endpoints, chunked backfill, upsert |
| 5-year climate backfill | **DONE** | 1,827 rows in `climate_observations` (Apr 2021 → Apr 2026) |
| Feature builder | **DONE** | 1,813 rows in `daily_features`; all 9 features computing correctly |
| Malaria model training | **DONE** | RF v1: recall=1.0 on test set, 64.7% on 2024+ eval window |
| Daily predictor | **DONE** | 1,813 predictions backfilled; upserts on re-run |
| Model evaluator | **DONE** | Confusion matrix + precision/recall/F1 vs actuals |
| Alert engine | **DONE** | Threshold check, 24h rate limit, alert_log insert |
| SMS sender | **DONE** | Bilingual templates, dry-run mode, Africa's Talking SDK |
| Daily scheduler | **DONE** | 4-step pipeline; per-step error isolation |
| FastAPI (`/health`, `/predictions/*`, `/alerts/*`) | **DONE** | All routes live |
| Streamlit dashboard | **DONE** | Risk gauges, rainfall charts, alert log, SMS preview |
| DHIS2 client | stub | Needs MOH API credentials |
| Kenya Met client | stub | Manual CSV ingest planned |
| Cholera model | stub | Week 2–3 |
| CHW PWA | stub | Week 4 |
| Superset dashboard | stub | Week 3 (pilot deployment) |

---

## Layer 1 — Data Sources

### 1.1 Open-Meteo API (`ingestion/open_meteo_client.py`)

- **Forecast URL:** `https://api.open-meteo.com/v1/forecast`
- **Archive URL:** `https://archive-api.open-meteo.com/v1/archive`
- **Licence:** CC BY 4.0 for data, MIT for code — no API key required
- **Kilifi coordinates:** latitude `-3.6333`, longitude `39.8500`
- **Variables pulled daily:**
  - `precipitation_sum` → `rainfall_mm` (mm)
  - `temperature_2m_max` → `temp_max_c` (°C)
  - `relative_humidity_2m_mean` → `humidity_pct` (%)
  - `windspeed_10m_max` → `windspeed_kmh` (km/h)
- **Chunking:** archive requests split into ≤90-day chunks with 0.5s pause between requests
- **Retry:** 5 retries with exponential backoff on 429/5xx responses
- **CLI:** `python -m ingestion.open_meteo_client forecast` / `backfill --years 5`

**Data loaded:** 1,827 daily rows covering April 2021 → April 2026.

### 1.2 Kenya Meteorological Department

- **URL:** `https://www.meteo.go.ke`
- **Status:** Stub — manual CSV download and ingest planned
- **Purpose:** Ground-truth validation of Open-Meteo API data for Kilifi/Malindi stations

### 1.3 DHIS2 — Kenya Ministry of Health

- **URL:** `https://hiskenya.org`
- **Status:** Stub — requires API credentials from Kenya MOH or KEMRI partnership
- **Data:** Outpatient malaria case counts, cholera notifications by facility
- **Endpoint pattern:** `GET /api/analytics?dimension=dx:MALARIA_CASES&dimension=ou:KILIFI_UID&period=LAST_5_YEARS`

---

## Layer 2 — Processing & ML Core

### 2.1 Feature Engineering (`processing/feature_builder.py`)

Runs daily after ingestion. Reads `climate_observations` + `disease_cases`, writes to `daily_features`.

| Feature | Description | Rationale |
|---|---|---|
| `rain_7d_sum` | Rolling 7-day rainfall total (mm) | Key driver of malaria vector breeding |
| `rain_14d_sum` | Rolling 14-day rainfall total (mm) | Cholera risk accumulates over longer window |
| `temp_anomaly` | Today's max temp vs historical daily mean for that calendar day | Elevated temps accelerate vector lifecycle |
| `humidity_7d_mean` | Rolling 7-day mean humidity (%) | High humidity prolongs mosquito survival |
| `rain_lag7` | Rainfall 7 days ago | Malaria cases lag rainfall by ~7–14 days |
| `rain_lag14` | Rainfall 14 days ago | Captures second peak of vector emergence |
| `cases_lag7` | Disease cases 7 days ago | Autoregressive feature — disease momentum |
| `month_sin` / `month_cos` | Cyclical month encoding via numpy sin/cos | Captures seasonal baseline transmission |
| `flood_flag` | Binary: `rain_7d_sum > 150mm` | Extreme flooding event indicator |

**Implementation notes:**
- `temp_anomaly` uses the dataset's own historical daily mean (same calendar day across all years) — no external reference required
- First 13 rows dropped (insufficient rolling history for `rain_14d_sum` / `rain_lag14`)
- Upsert on `feature_date` — fully idempotent; safe to re-run
- `--rebuild-all` flag recomputes entire history; `--since YYYY-MM-DD` for incremental updates

**Data loaded:** 1,813 daily feature rows covering April 2021 → April 2026.

### 2.2 ML Models

#### Malaria Model (`models/malaria_model.py`, `models/trainer.py`)

**Algorithm:** `RandomForestClassifier` (scikit-learn)

```python
RandomForestClassifier(
    n_estimators=200,
    max_depth=10,
    class_weight='balanced',  # surges are rare — prevents majority-class dominance
    random_state=42,
    n_jobs=-1,
)
```

**Target variable:** `cases_next_7d > mean_cases + 1.5 × std_cases` → binary surge flag

**Training:**
- Always use `TimeSeriesSplit(n_splits=5)` — never random split for time-series data
- Final model fit on full dataset after CV evaluation
- Hold-out test: last 20% of time-ordered data

**Trained model performance (v1, April 2026):**

| Set | Precision | Recall | F1 |
|---|---|---|---|
| CV mean (5 folds) | 0.161 ± 0.203 | 0.252 ± 0.343 | 0.181 ± 0.222 |
| Hold-out test (last 20%) | 0.350 | **1.000** | 0.519 |
| 2024+ evaluation vs actuals | 0.324 | 0.647 | 0.431 |

**Top features by importance:**

| Feature | Importance |
|---|---|
| `rain_14d_sum` | 0.210 |
| `humidity_7d_mean` | 0.204 |
| `rain_7d_sum` | 0.157 |
| `month_sin` | 0.136 |
| `month_cos` | 0.134 |

**Key note on class imbalance:** Surge rate is ~3.7% (rare events). `class_weight='balanced'` is critical. Optimise for recall (catching surges) — a false alarm is far cheaper than a missed surge.

**Retraining schedule:** Monthly as new Khairat case data accrues. CV metrics and feature importances are saved to `models/saved/malaria_model_meta.joblib`.

**Seed data:** Until real Khairat/DHIS2 case data is available, `database/seed_data/generate_malaria_cases.py` generates epidemiologically realistic synthetic cases (Poisson-sampled, rainfall-lagged, seasonally weighted). 1,813 synthetic rows inserted for model bootstrap.

#### Cholera Model

Planned — same architecture as malaria model. Target: `cholera_cases_next_7d > 0` (binary outbreak flag). Build in Week 2–3 once DHIS2 credentials are obtained.

### 2.3 Predictor (`models/predictor.py`)

Loads saved model → fetches today's feature row → writes `risk_score` (0–100) and `surge_predicted` to `predictions` table.

- `--backfill` flag fills all feature dates with no prediction yet
- Upsert on `(prediction_date, disease)` — idempotent
- `risk_score = round(surge_probability × 100)`

**1,813 predictions backfilled** across the full 5-year feature history.

### 2.4 Model Evaluator (`models/evaluate.py`)

Joins `predictions` against forward-looking `disease_cases` actuals. Outputs:
- Precision, recall, F1
- Confusion matrix (TN/FP/FN/TP)
- Counts: surges caught, missed, false alarms

Run: `python -m models.evaluate --since 2024-01-01`

### 2.5 Database Schema

PostgreSQL 15 + PostGIS 3.3. Key tables:

```sql
-- Daily climate observations
CREATE TABLE climate_observations (
    id SERIAL PRIMARY KEY,
    observed_date DATE NOT NULL,
    latitude DECIMAL(9,6),
    longitude DECIMAL(9,6),
    rainfall_mm DECIMAL(6,2),
    temp_max_c DECIMAL(5,2),
    humidity_pct DECIMAL(5,2),
    windspeed_kmh DECIMAL(6,2),          -- added: wind speed from Open-Meteo
    source VARCHAR(50),                   -- 'open_meteo' | 'kenya_met'
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (observed_date, source)        -- prevents duplicate ingestion
);

-- Computed features (one row per day)
CREATE TABLE daily_features (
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

-- Disease case counts (DHIS2 + Khairat registers)
CREATE TABLE disease_cases (
    id SERIAL PRIMARY KEY,
    case_date DATE NOT NULL,
    facility_id VARCHAR(100),
    disease VARCHAR(50),                  -- 'malaria' | 'cholera'
    case_count INTEGER,
    source VARCHAR(50),                   -- 'dhis2' | 'khairat_register'
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Model predictions
CREATE TABLE predictions (
    id SERIAL PRIMARY KEY,
    prediction_date DATE NOT NULL,
    model_version VARCHAR(50),
    disease VARCHAR(50),
    risk_score INTEGER CHECK (risk_score BETWEEN 0 AND 100),
    surge_predicted BOOLEAN,
    forecast_window_days INTEGER DEFAULT 7,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (prediction_date, disease)     -- one prediction per disease per day
);

-- Alert log (audit trail + UNICEF reporting)
CREATE TABLE alert_log (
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

-- CHW visit log (publicly exposed — UNICEF requirement)
CREATE TABLE chw_visits (
    id SERIAL PRIMARY KEY,
    visit_timestamp TIMESTAMPTZ DEFAULT NOW(),
    chw_id VARCHAR(100),
    household_gps GEOGRAPHY(POINT, 4326),
    alert_id INTEGER REFERENCES alert_log(id),
    children_screened INTEGER,
    referrals_made INTEGER,
    bednets_distributed INTEGER,
    visit_notes TEXT,
    synced_at TIMESTAMPTZ               -- NULL if still queued offline
);
```

### 2.6 REST API (FastAPI)

Base URL: `http://localhost:8000` (dev) / `https://api.wingudalili.ke` (prod)

| Method | Endpoint | Status | Description |
|---|---|---|---|
| `GET` | `/health` | **DONE** | System status, last ingestion time, model version |
| `GET` | `/predictions/current` | **DONE** | Today's risk scores for malaria + cholera |
| `GET` | `/predictions/history?days=30` | **DONE** | Historical predictions for dashboard |
| `GET` | `/predictions/public/metrics` | **DONE** | Unauthenticated UNICEF reporting endpoint |
| `GET` | `/alerts?limit=10` | **DONE** | Recent alerts with status |
| `POST` | `/alerts/{id}/acknowledge` | **DONE** | Nurse acknowledges an alert |
| `GET` | `/chw/tasks` | planned | Active tasks for CHW app |
| `POST` | `/chw/visits` | planned | Log a completed CHW visit (offline batch) |

All endpoints return JSON. `/predictions/public/metrics` is unauthenticated and satisfies UNICEF's requirement for publicly exposed real-time data.

---

## Layer 3 — Alerts & Dashboard

### 3.1 SMS Alerts (`alerts/alert_engine.py`, `alerts/sms_sender.py`)

- **SDK:** `africastalking` Python package (MIT licence)
- **Languages:** Every alert fires in both English and Swahili
- **Recipients:** `ALERT_RECIPIENTS_EN` / `ALERT_RECIPIENTS_SW` env vars (comma-separated phone numbers)
- **Thresholds:** `MALARIA_ALERT_THRESHOLD=65`, `CHOLERA_ALERT_THRESHOLD=55` (configurable)
- **Rate limiting:** One SMS per disease per 24-hour calendar window (checked against `alert_log`)
- **Dry-run mode:** `--dry-run` flag renders and logs both messages without calling Africa's Talking API

**Alert engine pipeline:**
1. Load today's risk score from `predictions` table
2. Check score against threshold
3. Check `alert_log` for same-day alert (rate limit)
4. If firing: render EN + SW templates → call `sms_sender` → write to `alert_log`

**Example SMS (English):**
```
Wingu Dalili: HIGH malaria risk for Kilifi.
Score: 96/100. Surge predicted in next 7 days.
Recommend: Check AL stock, brief clinical staff.
Dashboard: https://dashboard.wingudalili.ke
```

**Example SMS (Swahili):**
```
Onyo la Wingu Dalili: Hatari YA JUU ya malaria Kilifi.
Alama: 96/100. Mlipuko unatarajiwa ndani ya siku 7.
Pendekezo: Angalia dawa za AL, arifu wafanyakazi.
```

### 3.2 Daily Scheduler (`ingestion/scheduler.py`)

Runs the full pipeline in sequence at 06:00 EAT daily:

```
ingest → features → predict → alert
```

- Each step catches its own exceptions — a failed feature build won't block the alert check
- `--step ingest` runs a single step (useful for manual re-runs)
- `--dry-run` skips SMS but still writes predictions and features to DB

**Cron entry:**
```
0 6 * * * cd /opt/wingudalili && DATABASE_URL=... .venv/bin/python -m ingestion.scheduler >> /var/log/wingudalili/scheduler.log 2>&1
```

### 3.3 Streamlit Dashboard (`dashboard/app.py`)

Live operational dashboard for Khairat Hospital staff and UNICEF demo.

Run: `streamlit run dashboard/app.py`

**Panels:**

| Panel | Description |
|---|---|
| Risk score gauge | Plotly gauge 0–100, green/amber/red zones, threshold line |
| Status metrics | 7-day avg risk, peak score, flood days, rainfall last 7 days |
| Risk score trend | Time-series line chart with surge markers and threshold overlay |
| Rainfall vs risk | Bar chart (7-day rainfall) + scatter (rain → risk correlation) |
| Climate detail | Temperature and humidity trend lines |
| Alert log | Tabular history with `ProgressColumn` for score |
| SMS preview | Live EN + SW message preview with interactive risk score slider |
| UNICEF public metrics | Mirrors the `/predictions/public/metrics` API endpoint |

**Sidebar controls:** history window (30 days → 5 years), alert threshold sliders, data refresh button.

### 3.4 CHW Mobile App (React PWA) — Week 4

- **Framework:** React 18 + Vite
- **Design constraint:** Offline-first — IndexedDB queue, syncs on reconnect
- **Key screens:** Home (risk banner), My Tasks, Log Visit, Sync Status
- **Auth:** Token link sent via SMS on CHW registration

---

## Infrastructure & Deployment

### Development (local)

```bash
# Start database
docker compose up db -d

# Run full pipeline
DATABASE_URL=postgresql://kiliclinic:password@localhost:5432/kiliclinic \
  .venv/bin/python -m ingestion.scheduler --dry-run

# Start API
DATABASE_URL=... .venv/bin/uvicorn api.main:app --port 8000

# Start dashboard
DATABASE_URL=... .venv/bin/streamlit run dashboard/app.py
```

All services via `docker-compose`:
```yaml
services:
  db:        # PostgreSQL 15 + PostGIS on port 5432
  api:       # FastAPI on port 8000
  scheduler: # Python daily pipeline runner
  superset:  # Apache Superset on port 8088 (production)
  chw-app:   # Vite dev server on port 5173
```

### Python Environment

```bash
uv venv .venv --python 3.12
uv pip install requests psycopg2-binary pandas numpy scikit-learn \
               joblib sqlalchemy fastapi uvicorn streamlit plotly
```

### Production (recommended: single VPS)

- **Provider:** DigitalOcean Droplet ($12/month, 2GB RAM) or Azure B1s free tier
- **OS:** Ubuntu 24.04 LTS
- **Process manager:** `systemd` for scheduler, `gunicorn` for API, `streamlit` as service
- **Reverse proxy:** Nginx
- **SSL:** Let's Encrypt (free)
- **Database backups:** Daily `pg_dump` to object storage

### Environment variables (`.env.example`)

```bash
# Database
DATABASE_URL=postgresql://kiliclinic:password@db:5432/kiliclinic

# Africa's Talking
AT_USERNAME=your_username
AT_API_KEY=your_api_key
AT_SENDER_ID=Wingu Dalili

# Alert recipients (comma-separated phone numbers)
ALERT_RECIPIENTS_EN=+254700000001,+254700000002
ALERT_RECIPIENTS_SW=+254700000001,+254700000002

# Alert thresholds (0-100)
MALARIA_ALERT_THRESHOLD=65
CHOLERA_ALERT_THRESHOLD=55

# DHIS2
DHIS2_BASE_URL=https://hiskenya.org
DHIS2_USERNAME=your_username
DHIS2_PASSWORD=your_password
DHIS2_KILIFI_ORG_UNIT=your_org_unit_uid

# App
APP_SECRET_KEY=generate_a_random_string
PUBLIC_METRICS_URL=https://dashboard.wingudalili.ke/public
```

---

## Open-Source Compliance (UNICEF Requirement)

All components are licensed under MIT or equivalent permissive open-source licences:

| Component | Licence |
|---|---|
| Python ingestion + ML code | MIT (this repo) |
| scikit-learn | BSD-3-Clause |
| pandas, numpy | BSD-3-Clause |
| FastAPI | MIT |
| Streamlit | Apache-2.0 |
| Plotly | MIT |
| PostgreSQL | PostgreSQL Licence (OSI-approved) |
| PostGIS | GPL-2.0 |
| Apache Superset | Apache-2.0 |
| Africa's Talking Python SDK | MIT |
| React + Vite | MIT |
| Open-Meteo data | CC BY 4.0 |
| uv (package manager) | MIT |

**GitHub repository:** Publish at `github.com/[your-org]/wingu-dalili`
Commit history, issues, and README must be public and active before UNICEF EOI submission.

---

## UNICEF Reporting Metrics (Public API)

The `/predictions/public/metrics` endpoint exposes the following in real time:

```json
{
  "last_updated": "2026-04-10T18:14:35Z",
  "location": "Kilifi County, Kenya",
  "facility": "Khairat Hospital",
  "current_malaria_risk_score": 0,
  "current_cholera_risk_score": 0,
  "alerts_fired_last_30_days": 0,
  "chw_visits_logged_last_30_days": 0,
  "children_screened_last_30_days": 0,
  "referrals_made_last_30_days": 0,
  "model_last_retrained": "2026-04-10",
  "days_advance_warning_avg": 9.0
}
```

---

## Development Phases (5-Week Sprint to UNICEF EOI)

### Week 1–2: Core pipeline
- [x] Set up PostgreSQL schema and Docker environment
- [x] Build Open-Meteo ingestion client
- [x] Backfill 5 years of Kilifi weather data (1,827 rows)
- [x] Build feature engineering pipeline (1,813 feature rows)
- [x] Train initial malaria RandomForest model (recall=1.0 on test set)
- [x] Build daily predictor and backfill 1,813 predictions
- [x] Build model evaluator (confusion matrix vs actuals)
- [x] Build alert engine with bilingual SMS + 24h rate limiting
- [x] Build daily scheduler (4-step pipeline)
- [x] FastAPI with all core endpoints live
- [x] Streamlit dashboard with risk gauges, charts, alert log, SMS preview
- [ ] Obtain historical case data from Khairat + DHIS2
- [ ] Train on real case data (replace synthetic seed)

### Week 3: Pilot at Khairat Hospital
- [ ] Deploy to VPS
- [ ] Configure Africa's Talking SMS with Khairat charge nurse number
- [ ] Run live for 5–7 days, capture first real alert
- [ ] Connect Superset dashboard for production use (optional — Streamlit covers pilot needs)
- [ ] Document pilot with screenshots and alert logs for EOI

### Week 4: CHW app + partners
- [ ] Build CHW PWA (home screen + visit logger + offline sync)
- [ ] Onboard 2–3 Khairat-affiliated CHWs to test app
- [ ] Reach out to KEMRI Kilifi and Pwani University for data partnership
- [ ] Obtain letter of support from Kilifi County Health Department

### Week 5: EOI preparation
- [ ] Publish GitHub repo with full README and architecture docs
- [ ] Enable `/predictions/public/metrics` with live data
- [ ] Write UNICEF Expression of Interest using pilot evidence
- [ ] Submit by 17 May 2026

---

## Key Contacts & Data Partnerships

| Partner | Role | Data / Support needed |
|---|---|---|
| Khairat Hospital, Kilifi | Anchor clinical partner | Historical patient registers, CHW network, pilot site |
| KEMRI Kilifi campus | Research validation | Historical malaria case data, epidemiological review |
| Pwani University | Academic partner (alternative) | Health sciences faculty endorsement |
| Kenya Met Department | Climate data | Historical station data for model training |
| iHub Nairobi / Strathmore iLab | Open-source credibility | Code review, open-source mentorship letter |
| Kilifi County Health Dept | Government endorsement | Letter of support for EOI |

---

*Document version: 2.0 — April 2026*
*Updated to reflect implemented codebase (Weeks 1–2 sprint complete)*
*Licence: MIT — free to use, modify, and distribute*
