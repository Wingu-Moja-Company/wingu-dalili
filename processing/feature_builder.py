"""
Feature engineering pipeline for Wingu Dalili.

Reads from:
  - climate_observations  (rainfall, temp, humidity — from Open-Meteo / Kenya Met)
  - disease_cases         (malaria case counts — from DHIS2 / Khairat)

Computes and upserts into daily_features (one row per calendar day):
  rain_7d_sum       Rolling 7-day rainfall total (mm)
  rain_14d_sum      Rolling 14-day rainfall total (mm)
  temp_anomaly      Today's max temp vs historical daily mean for that calendar day
  humidity_7d_mean  Rolling 7-day mean humidity (%)
  rain_lag7         Rainfall 7 days ago (mm)
  rain_lag14        Rainfall 14 days ago (mm)
  cases_lag7        Total disease cases 7 days ago
  month_sin         sin(2π × month / 12)  — cyclical month encoding
  month_cos         cos(2π × month / 12)
  flood_flag        True when rain_7d_sum > 150 mm

Run daily after ingestion:
    python -m processing.feature_builder
    python -m processing.feature_builder --since 2024-01-01
    python -m processing.feature_builder --rebuild-all
"""

from __future__ import annotations

import logging
import math
import os
from datetime import date, timedelta

import numpy as np
import pandas as pd
import psycopg2
import psycopg2.extras
from sqlalchemy import create_engine

logger = logging.getLogger(__name__)

FLOOD_THRESHOLD_MM = 150.0
MIN_HISTORY_DAYS = 14  # need at least 14 days of climate data to compute all features


# ---------------------------------------------------------------------------
# Database I/O
# ---------------------------------------------------------------------------

def _load_climate(conn, since: date | None = None) -> pd.DataFrame:
    """
    Load climate_observations into a DataFrame indexed by observed_date.

    If `since` is given, loads from (since - 14 days) to capture enough
    history for rolling windows even when doing a partial rebuild.
    """
    lookback_start = (since - timedelta(days=14)) if since else None

    if lookback_start:
        sql = text("""
            SELECT
                observed_date,
                AVG(rainfall_mm)   AS rainfall_mm,
                AVG(temp_max_c)    AS temp_max_c,
                AVG(humidity_pct)  AS humidity_pct
            FROM climate_observations
            WHERE observed_date >= :lookback_start
            GROUP BY observed_date
            ORDER BY observed_date
        """)
        params = {"lookback_start": lookback_start}
    else:
        sql = text("""
            SELECT
                observed_date,
                AVG(rainfall_mm)   AS rainfall_mm,
                AVG(temp_max_c)    AS temp_max_c,
                AVG(humidity_pct)  AS humidity_pct
            FROM climate_observations
            GROUP BY observed_date
            ORDER BY observed_date
        """)
        params = {}

    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as sa_conn:
        df = pd.read_sql(sql, sa_conn, params=params, parse_dates=["observed_date"])
    df = df.set_index("observed_date").sort_index()
    return df


def _load_cases(conn, since: date | None = None) -> pd.DataFrame:
    """
    Load daily total case counts (all diseases combined) for cases_lag7.

    Returns a Series indexed by case_date.
    """
    lookback_start = (since - timedelta(days=7)) if since else None

    if lookback_start:
        sql = text("""
            SELECT
                case_date,
                SUM(case_count) AS total_cases
            FROM disease_cases
            WHERE case_date >= :lookback_start
            GROUP BY case_date
            ORDER BY case_date
        """)
        params = {"lookback_start": lookback_start}
    else:
        sql = text("""
            SELECT
                case_date,
                SUM(case_count) AS total_cases
            FROM disease_cases
            GROUP BY case_date
            ORDER BY case_date
        """)
        params = {}

    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as sa_conn:
        df = pd.read_sql(sql, sa_conn, params=params, parse_dates=["case_date"])
    if df.empty:
        return pd.Series(dtype=float, name="total_cases")
    return df.set_index("case_date")["total_cases"].sort_index()


def _upsert_features(conn, rows: list[dict]) -> int:
    """
    Upsert a list of feature dicts into daily_features.
    On conflict (feature_date already exists) updates all computed columns.
    """
    if not rows:
        return 0

    sql = """
        INSERT INTO daily_features
            (feature_date, rain_7d_sum, rain_14d_sum, temp_anomaly,
             humidity_7d_mean, rain_lag7, rain_lag14, cases_lag7,
             month_sin, month_cos, flood_flag)
        VALUES
            (%(feature_date)s, %(rain_7d_sum)s, %(rain_14d_sum)s, %(temp_anomaly)s,
             %(humidity_7d_mean)s, %(rain_lag7)s, %(rain_lag14)s, %(cases_lag7)s,
             %(month_sin)s, %(month_cos)s, %(flood_flag)s)
        ON CONFLICT (feature_date) DO UPDATE SET
            rain_7d_sum      = EXCLUDED.rain_7d_sum,
            rain_14d_sum     = EXCLUDED.rain_14d_sum,
            temp_anomaly     = EXCLUDED.temp_anomaly,
            humidity_7d_mean = EXCLUDED.humidity_7d_mean,
            rain_lag7        = EXCLUDED.rain_lag7,
            rain_lag14       = EXCLUDED.rain_lag14,
            cases_lag7       = EXCLUDED.cases_lag7,
            month_sin        = EXCLUDED.month_sin,
            month_cos        = EXCLUDED.month_cos,
            flood_flag       = EXCLUDED.flood_flag
    """

    with conn.cursor() as cur:
        psycopg2.extras.execute_batch(cur, sql, rows, page_size=500)
    conn.commit()
    return len(rows)


# ---------------------------------------------------------------------------
# Feature computation
# ---------------------------------------------------------------------------

def _compute_temp_anomaly(df: pd.DataFrame) -> pd.Series:
    """
    For each day compute: today's temp_max_c − mean(temp_max_c) for that
    (month, day) across all available years in the dataset.

    This approximates a climatological daily baseline without requiring an
    external reference dataset.
    """
    df = df.copy()
    df["month"] = df.index.month
    df["day"] = df.index.day

    daily_mean = (
        df.groupby(["month", "day"])["temp_max_c"]
        .mean()
        .rename("daily_mean_temp")
    )

    df = df.join(daily_mean, on=["month", "day"])
    anomaly = df["temp_max_c"] - df["daily_mean_temp"]
    anomaly.index = df.index
    return anomaly


def build_features(
    climate_df: pd.DataFrame,
    cases_series: pd.Series,
) -> pd.DataFrame:
    """
    Pure-Python feature computation — no DB calls.

    Args:
        climate_df:   DataFrame indexed by date with columns
                      [rainfall_mm, temp_max_c, humidity_pct]
        cases_series: Series indexed by date with total daily case counts

    Returns:
        DataFrame indexed by date with all feature columns.
        Rows with insufficient history (first 13 days) are dropped.
    """
    df = climate_df.copy()

    # Rolling rainfall
    df["rain_7d_sum"] = (
        df["rainfall_mm"].rolling(7, min_periods=7).sum()
    )
    df["rain_14d_sum"] = (
        df["rainfall_mm"].rolling(14, min_periods=14).sum()
    )

    # Rolling humidity
    df["humidity_7d_mean"] = (
        df["humidity_pct"].rolling(7, min_periods=7).mean()
    )

    # Temperature anomaly vs historical daily mean
    df["temp_anomaly"] = _compute_temp_anomaly(df)

    # Lag features — shift by N days (looks backward)
    df["rain_lag7"] = df["rainfall_mm"].shift(7)
    df["rain_lag14"] = df["rainfall_mm"].shift(14)

    # Disease case lag — reindex to climate calendar, fill missing with 0
    if not cases_series.empty:
        cases_aligned = cases_series.reindex(df.index, fill_value=0)
        df["cases_lag7"] = cases_aligned.shift(7)
    else:
        df["cases_lag7"] = None

    # Cyclical month encoding
    month = df.index.month.to_numpy(dtype=float)
    df["month_sin"] = np.sin(2 * math.pi * month / 12)
    df["month_cos"] = np.cos(2 * math.pi * month / 12)

    # Flood flag
    df["flood_flag"] = df["rain_7d_sum"] > FLOOD_THRESHOLD_MM

    # Drop rows that can't have valid rolling features (first 13 days)
    df = df.dropna(subset=["rain_7d_sum", "rain_14d_sum", "rain_lag14"])

    feature_cols = [
        "rain_7d_sum", "rain_14d_sum", "temp_anomaly",
        "humidity_7d_mean", "rain_lag7", "rain_lag14",
        "cases_lag7", "month_sin", "month_cos", "flood_flag",
    ]
    return df[feature_cols]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run(
    since: date | None = None,
    db_url: str | None = None,
) -> int:
    """
    Build (or rebuild) daily_features rows.

    Args:
        since:   Only compute features for dates >= this date.
                 Pass None to rebuild the full history (slow but idempotent).
        db_url:  Postgres connection string. Defaults to DATABASE_URL env var.

    Returns:
        Number of rows upserted.
    """
    url = db_url or os.environ["DATABASE_URL"]

    with psycopg2.connect(url) as conn:
        logger.info("Loading climate observations (since=%s)…", since)
        climate_df = _load_climate(conn, since)

        if len(climate_df) < MIN_HISTORY_DAYS:
            logger.warning(
                "Only %d climate rows available — need at least %d. "
                "Run the backfill first.",
                len(climate_df), MIN_HISTORY_DAYS,
            )
            return 0

        logger.info("Loading disease cases…")
        cases_series = _load_cases(conn, since)

        logger.info("Computing features for %d climate days…", len(climate_df))
        features_df = build_features(climate_df, cases_series)

        # If `since` is set, trim to only the requested date range
        if since:
            features_df = features_df[features_df.index.date >= since]

        if features_df.empty:
            logger.info("No new feature rows to write.")
            return 0

        rows = [
            {
                "feature_date": idx.date(),
                "rain_7d_sum":      _to_py(row["rain_7d_sum"]),
                "rain_14d_sum":     _to_py(row["rain_14d_sum"]),
                "temp_anomaly":     _to_py(row["temp_anomaly"]),
                "humidity_7d_mean": _to_py(row["humidity_7d_mean"]),
                "rain_lag7":        _to_py(row["rain_lag7"]),
                "rain_lag14":       _to_py(row["rain_lag14"]),
                "cases_lag7":       _to_py_int(row["cases_lag7"]),
                "month_sin":        _to_py(row["month_sin"]),
                "month_cos":        _to_py(row["month_cos"]),
                "flood_flag":       bool(row["flood_flag"]),
            }
            for idx, row in features_df.iterrows()
        ]

        logger.info("Upserting %d feature rows…", len(rows))
        inserted = _upsert_features(conn, rows)

    logger.info("Feature build complete — %d rows written.", inserted)
    return inserted


def _to_py(val) -> float | None:
    """Convert numpy scalar → Python float, preserving None/NaN as None."""
    import math as _math
    if val is None:
        return None
    try:
        f = float(val)
        return None if _math.isnan(f) else round(f, 6)
    except (TypeError, ValueError):
        return None


def _to_py_int(val) -> int | None:
    if val is None:
        return None
    try:
        import math as _math
        f = float(val)
        return None if _math.isnan(f) else int(f)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Build daily_features from climate_observations and disease_cases."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--since",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="Only compute features for dates >= SINCE (default: yesterday).",
    )
    group.add_argument(
        "--rebuild-all",
        action="store_true",
        help="Recompute features for the entire climate history.",
    )
    args = parser.parse_args()

    if args.rebuild_all:
        since = None
    elif args.since:
        since = args.since
    else:
        since = date.today() - timedelta(days=1)

    written = run(since=since)
    print(f"Done — {written} rows written to daily_features.")


if __name__ == "__main__":
    main()
