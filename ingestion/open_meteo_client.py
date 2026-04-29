"""
Open-Meteo ingestion client for Wingu Dalili.

Pulls daily climate data for Kilifi County, Kenya from:
  - Forecast API: https://api.open-meteo.com/v1/forecast  (today + 7-day outlook)
  - Archive API:  https://archive-api.open-meteo.com/v1/archive  (historical backfill)

No API key required. Data licence: CC BY 4.0.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterator

import psycopg2
import psycopg2.extras
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Kilifi County, Kenya — Khairat Hospital catchment area
# ---------------------------------------------------------------------------
KILIFI_LAT = -3.6333
KILIFI_LON = 39.8500

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

# Variables to request from both endpoints
DAILY_VARIABLES = [
    "precipitation_sum",       # mm — rainfall
    "temperature_2m_max",      # °C — daily max temp
    "relative_humidity_2m_mean",  # % — mean humidity
    "windspeed_10m_max",       # km/h — wind speed
]

# Open-Meteo returns at most ~92 days per archive request; stay well under
_ARCHIVE_CHUNK_DAYS = 90

# Retry config for transient network errors
_RETRY_TOTAL = 5
_RETRY_BACKOFF = 1.0  # seconds
_REQUEST_TIMEOUT = 30  # seconds


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class ClimateObservation:
    observed_date: date
    latitude: float
    longitude: float
    rainfall_mm: float | None
    temp_max_c: float | None
    humidity_pct: float | None
    windspeed_kmh: float | None
    source: str = "open_meteo"


# ---------------------------------------------------------------------------
# HTTP session with retry logic
# ---------------------------------------------------------------------------

def _build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=_RETRY_TOTAL,
        backoff_factor=_RETRY_BACKOFF,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def _fetch_daily(
    session: requests.Session,
    url: str,
    start_date: date,
    end_date: date,
) -> list[ClimateObservation]:
    """
    Call one Open-Meteo endpoint and parse the daily response into a list
    of ClimateObservation objects.
    """
    params = {
        "latitude": KILIFI_LAT,
        "longitude": KILIFI_LON,
        "daily": ",".join(DAILY_VARIABLES),
        "timezone": "Africa/Nairobi",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
    }

    logger.debug("GET %s params=%s", url, params)
    resp = session.get(url, params=params, timeout=_REQUEST_TIMEOUT)
    resp.raise_for_status()
    payload = resp.json()

    daily = payload.get("daily", {})
    dates: list[str] = daily.get("time", [])

    if not dates:
        logger.warning("Open-Meteo returned no daily rows for %s–%s", start_date, end_date)
        return []

    def _safe(key: str, idx: int) -> float | None:
        val = daily.get(key, [None])[idx]
        return float(val) if val is not None else None

    observations: list[ClimateObservation] = []
    for i, date_str in enumerate(dates):
        obs = ClimateObservation(
            observed_date=date.fromisoformat(date_str),
            latitude=payload["latitude"],
            longitude=payload["longitude"],
            rainfall_mm=_safe("precipitation_sum", i),
            temp_max_c=_safe("temperature_2m_max", i),
            humidity_pct=_safe("relative_humidity_2m_mean", i),
            windspeed_kmh=_safe("windspeed_10m_max", i),
        )
        observations.append(obs)

    logger.info(
        "Fetched %d observations from Open-Meteo (%s–%s)",
        len(observations), start_date, end_date,
    )
    return observations


def _date_chunks(start: date, end: date, chunk_days: int) -> Iterator[tuple[date, date]]:
    """Yield (chunk_start, chunk_end) pairs that together span start→end."""
    cursor = start
    while cursor <= end:
        chunk_end = min(cursor + timedelta(days=chunk_days - 1), end)
        yield cursor, chunk_end
        cursor = chunk_end + timedelta(days=1)


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def fetch_forecast(days_ahead: int = 7) -> list[ClimateObservation]:
    """
    Pull today + `days_ahead` days of forecast data.

    Used by the daily scheduler to extend the climate table with near-future
    values so the feature builder can generate lag features for predictions.
    """
    today = date.today()
    end = today + timedelta(days=days_ahead)
    session = _build_session()
    return _fetch_daily(session, FORECAST_URL, today, end)


def fetch_historical(
    start_date: date,
    end_date: date | None = None,
) -> list[ClimateObservation]:
    """
    Pull historical climate data from the Open-Meteo archive API.

    Automatically chunks large date ranges into ≤90-day requests to stay
    within the API's response-size comfort zone.

    Args:
        start_date: First date to retrieve (inclusive).
        end_date:   Last date to retrieve (inclusive). Defaults to yesterday
                    (the archive lags real-time by ~1 day).
    """
    if end_date is None:
        end_date = date.today() - timedelta(days=1)

    if start_date > end_date:
        raise ValueError(f"start_date {start_date} is after end_date {end_date}")

    session = _build_session()
    all_observations: list[ClimateObservation] = []

    for chunk_start, chunk_end in _date_chunks(start_date, end_date, _ARCHIVE_CHUNK_DAYS):
        obs = _fetch_daily(session, ARCHIVE_URL, chunk_start, chunk_end)
        all_observations.extend(obs)
        # Be polite to the free API — small pause between chunks
        if chunk_end < end_date:
            time.sleep(0.5)

    return all_observations


def backfill_years(years: int = 5) -> list[ClimateObservation]:
    """
    Convenience wrapper: pull `years` of historical data ending yesterday.

    Typical usage at project initialisation:
        observations = backfill_years(5)
        save_to_db(observations, db_url)
    """
    end_date = date.today() - timedelta(days=1)
    start_date = date(end_date.year - years, end_date.month, end_date.day)
    logger.info("Starting %d-year backfill: %s → %s", years, start_date, end_date)
    return fetch_historical(start_date, end_date)


# ---------------------------------------------------------------------------
# Database persistence
# ---------------------------------------------------------------------------

def save_to_db(
    observations: list[ClimateObservation],
    db_url: str | None = None,
) -> int:
    """
    Upsert observations into the `climate_observations` table.

    Uses INSERT … ON CONFLICT DO NOTHING so re-running ingestion is safe.

    Returns:
        Number of rows inserted (conflicts excluded).
    """
    if not observations:
        logger.info("No observations to save.")
        return 0

    url = db_url or os.environ["DATABASE_URL"]

    insert_sql = """
        INSERT INTO climate_observations
            (observed_date, latitude, longitude,
             rainfall_mm, temp_max_c, humidity_pct, windspeed_kmh, source)
        VALUES
            (%(observed_date)s, %(latitude)s, %(longitude)s,
             %(rainfall_mm)s, %(temp_max_c)s, %(humidity_pct)s,
             %(windspeed_kmh)s, %(source)s)
        ON CONFLICT (observed_date, source)
        DO NOTHING
    """

    rows = [
        {
            "observed_date": obs.observed_date,
            "latitude": obs.latitude,
            "longitude": obs.longitude,
            "rainfall_mm": obs.rainfall_mm,
            "temp_max_c": obs.temp_max_c,
            "humidity_pct": obs.humidity_pct,
            "windspeed_kmh": obs.windspeed_kmh,
            "source": obs.source,
        }
        for obs in observations
    ]

    with psycopg2.connect(url) as conn:
        with conn.cursor() as cur:
            psycopg2.extras.execute_batch(cur, insert_sql, rows, page_size=500)
            inserted = cur.rowcount  # rows affected by last batch call
        conn.commit()

    logger.info("Saved %d climate observations to database.", len(rows))
    return len(rows)


# ---------------------------------------------------------------------------
# CLI entry point — useful for manual backfills
# ---------------------------------------------------------------------------

def _parse_args() -> tuple[date, date]:
    import argparse

    parser = argparse.ArgumentParser(
        description="Ingest Open-Meteo climate data for Kilifi County."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # kiliclinic-ingest forecast
    subparsers.add_parser("forecast", help="Fetch today + 7-day forecast.")

    # kiliclinic-ingest backfill --years 5
    backfill_parser = subparsers.add_parser(
        "backfill", help="Backfill historical data."
    )
    backfill_parser.add_argument(
        "--years", type=int, default=5, help="Number of years to backfill (default: 5)."
    )
    backfill_parser.add_argument(
        "--start", type=date.fromisoformat, help="Explicit start date (YYYY-MM-DD)."
    )
    backfill_parser.add_argument(
        "--end", type=date.fromisoformat, help="Explicit end date (YYYY-MM-DD, default: yesterday)."
    )

    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    args = _parse_args()

    if args.command == "forecast":
        observations = fetch_forecast()
    else:  # backfill
        if args.start:
            end = args.end or (date.today() - timedelta(days=1))
            observations = fetch_historical(args.start, end)
        else:
            observations = backfill_years(args.years)

    saved = save_to_db(observations)
    print(f"Done — {saved} rows written to climate_observations.")


if __name__ == "__main__":
    main()
