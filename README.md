# Wingu Dalili

**Climate-triggered disease early warning system for Kilifi County, Kenya**

Wingu Dalili ("weather signal" in Swahili) is an open-source, AI-powered early warning system that predicts malaria and cholera surges 7 to 14 days in advance by correlating real-time climate data with historical disease case counts. When predicted risk exceeds a configurable threshold, the system automatically alerts Khairat Hospital clinical staff via SMS and dispatches tasks to community health workers via a mobile app.

---

## The Problem

Kilifi County experiences recurring malaria and cholera surges that overwhelm health facilities like Khairat Hospital. By the time rising case counts are visible, hospitals are already understocked on essential medicines, understaffed, and community health workers have no time to mobilise. Climate variables — rainfall, temperature, humidity — precede outbreaks by 7 to 14 days, but no affordable tool exists to translate this signal into actionable alerts for frontline facilities.

---

## How It Works

```
Open-Meteo API + Kenya Met Dept + DHIS2
        |
        v
Daily weather ingestion
        |
        v
Feature engineering (rolling rainfall, lag features, temp anomaly)
        |
        v
RandomForest ML model --> risk score (0-100)
        |
        v
Alert engine --> bilingual SMS (English + Swahili) to clinical staff
             --> CHW task dispatch via mobile PWA
             --> Streamlit dashboard + public metrics API
```

---

## System Components

| Component | Description | Status |
|---|---|---|
| `ingestion/` | Daily weather data from Open-Meteo; DHIS2 and Kenya Met stubs | Live |
| `processing/` | Feature engineering: rolling stats, lag features, anomalies | Live |
| `models/` | RandomForest malaria model; cholera model stub | Live |
| `alerts/` | Bilingual SMS via Africa's Talking; 24h rate limiting | Live |
| `api/` | FastAPI REST layer with public metrics endpoint | Live |
| `dashboard/` | Streamlit operational dashboard for hospital staff | Live |
| `chw-app/` | React PWA for community health workers (offline-first) | In development |
| `database/` | PostgreSQL 15 + PostGIS schema | Live |

---

## Quickstart (local)

**Prerequisites:** Docker, Python 3.12, `uv`

```bash
# Clone the repo
git clone https://github.com/Wingu-Moja-Company/wingu-dalili.git
cd wingu-dalili

# Copy and fill in environment variables
cp .env.example .env

# Start the database
docker compose up db -d

# Create Python environment and install dependencies
uv venv .venv --python 3.12
uv pip install -r ingestion/requirements.txt -r processing/requirements.txt \
               -r models/requirements.txt -r alerts/requirements.txt \
               -r api/requirements.txt

# Apply database schema
psql $DATABASE_URL < database/schema.sql

# Run the full pipeline (dry-run — no SMS sent)
.venv/bin/python -m ingestion.scheduler --dry-run

# Start the API
.venv/bin/uvicorn api.main:app --port 8000

# Start the dashboard
.venv/bin/streamlit run dashboard/app.py
```

---

## Model Performance (v1, April 2026)

Trained on 5 years of Kilifi climate data with synthetic disease case counts pending real DHIS2 data integration.

| Evaluation set | Precision | Recall | F1 |
|---|---|---|---|
| Hold-out test (last 20%) | 0.35 | 1.00 | 0.52 |
| 2024+ window vs actuals | 0.32 | 0.65 | 0.43 |

The model is optimised for recall — a missed surge is far more harmful than a false alarm.

---

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | System status and model version |
| `GET` | `/predictions/current` | Today's malaria and cholera risk scores |
| `GET` | `/predictions/history?days=30` | Historical predictions |
| `GET` | `/predictions/public/metrics` | Unauthenticated UNICEF reporting endpoint |
| `GET` | `/alerts` | Recent alerts with acknowledgement status |
| `POST` | `/alerts/{id}/acknowledge` | Acknowledge an alert |

---

## Environment Variables

See `.env.example` for the full list. Key variables:

```bash
DATABASE_URL=postgresql://user:password@localhost:5432/kiliclinic
AT_USERNAME=your_africastalking_username
AT_API_KEY=your_africastalking_api_key
MALARIA_ALERT_THRESHOLD=65
ALERT_RECIPIENTS_EN=+254700000001
ALERT_RECIPIENTS_SW=+254700000001
```

---

## Deployment

The full stack runs on a single VPS (2GB RAM is sufficient). See `docker-compose.yml` for the service definitions and `ARCHITECTURE.md` for detailed infrastructure documentation.

---

## Licence

MIT — free to use, modify, and distribute. See [LICENSE](LICENSE).

---

## Context

Built for the UNICEF Venture Fund EOI submission (May 2026) as an open-source, locally deployable health early warning system for Khairat Hospital, Kilifi County, Kenya.
