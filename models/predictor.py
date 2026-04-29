"""
Daily inference runner for Wingu Dalili.

Loads today's features from daily_features, runs the saved model,
and upserts a row into the predictions table.

Usage:
    python -m models.predictor                        # predict for today
    python -m models.predictor --date 2026-03-15      # predict for a past date
    python -m models.predictor --backfill             # predict for all dates with features but no prediction
"""

from __future__ import annotations

import logging
import os
from datetime import date

import numpy as np
import psycopg2
import psycopg2.extras
from sqlalchemy import create_engine, text

from models.malaria_model import FEATURE_COLS, load, predict_risk_score

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Feature loading
# ---------------------------------------------------------------------------

def load_features_for_date(target_date: date, db_url: str) -> np.ndarray | None:
    """
    Fetch the feature row for a given date from daily_features.
    Returns None if the date has no feature row yet (run feature_builder first).
    """
    engine = create_engine(db_url)
    sql = text("""
        SELECT
            rain_7d_sum, rain_14d_sum, temp_anomaly,
            humidity_7d_mean, rain_lag7, rain_lag14,
            cases_lag7, month_sin, month_cos,
            flood_flag::int AS flood_flag
        FROM daily_features
        WHERE feature_date = :d
        LIMIT 1
    """)
    with engine.connect() as conn:
        row = conn.execute(sql, {"d": target_date}).fetchone()

    if row is None:
        logger.warning("No feature row for %s — run feature_builder first.", target_date)
        return None

    return np.array([float(v) if v is not None else 0.0 for v in row], dtype=float)


def load_all_unpredicted_dates(db_url: str) -> list[date]:
    """Return all feature_dates that have no prediction row yet."""
    engine = create_engine(db_url)
    sql = text("""
        SELECT f.feature_date
        FROM daily_features f
        LEFT JOIN predictions p
            ON p.prediction_date = f.feature_date AND p.disease = 'malaria'
        WHERE p.id IS NULL
        ORDER BY f.feature_date
    """)
    with engine.connect() as conn:
        rows = conn.execute(sql).fetchall()
    return [r[0] for r in rows]


# ---------------------------------------------------------------------------
# DB write
# ---------------------------------------------------------------------------

def upsert_prediction(
    target_date: date,
    risk_score: int,
    surge_predicted: bool,
    model_version: str,
    db_url: str,
    disease: str = "malaria",
    forecast_window_days: int = 7,
) -> None:
    sql = """
        INSERT INTO predictions
            (prediction_date, model_version, disease,
             risk_score, surge_predicted, forecast_window_days)
        VALUES
            (%(date)s, %(version)s, %(disease)s,
             %(score)s, %(surge)s, %(window)s)
        ON CONFLICT (prediction_date, disease)
        DO UPDATE SET
            risk_score          = EXCLUDED.risk_score,
            surge_predicted     = EXCLUDED.surge_predicted,
            model_version       = EXCLUDED.model_version,
            forecast_window_days = EXCLUDED.forecast_window_days
    """
    with psycopg2.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, {
                "date":    target_date,
                "version": model_version,
                "disease": disease,
                "score":   risk_score,
                "surge":   surge_predicted,
                "window":  forecast_window_days,
            })
        conn.commit()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run(
    target_date: date | None = None,
    backfill: bool = False,
    db_url: str | None = None,
) -> list[dict]:
    """
    Run inference and persist predictions.

    Args:
        target_date: Date to predict for. Defaults to today. Ignored if backfill=True.
        backfill:    If True, predict for every feature_date with no prediction yet.
        db_url:      Postgres connection string. Defaults to DATABASE_URL env var.

    Returns:
        List of result dicts (one per predicted date).
    """
    url = db_url or os.environ["DATABASE_URL"]

    logger.info("Loading model…")
    model, metadata = load()
    model_version = metadata["model_version"]

    if backfill:
        dates = load_all_unpredicted_dates(url)
        logger.info("Backfill mode: %d dates to predict.", len(dates))
    else:
        dates = [target_date or date.today()]

    results = []
    for d in dates:
        features = load_features_for_date(d, url)
        if features is None:
            continue

        risk_score, surge_predicted = predict_risk_score(model, features)

        # Clamp to valid range as a defence-in-depth guard
        risk_score = max(0, min(100, int(risk_score)))

        upsert_prediction(
            target_date=d,
            risk_score=risk_score,
            surge_predicted=bool(surge_predicted),
            model_version=model_version,
            db_url=url,
        )

        results.append({
            "date": d,
            "risk_score": risk_score,
            "surge_predicted": surge_predicted,
        })
        logger.info(
            "%s → risk_score=%d  surge=%s",
            d, risk_score, surge_predicted,
        )

    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    parser = argparse.ArgumentParser(description="Run malaria surge inference.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                       help="Predict for a specific date (default: today).")
    group.add_argument("--backfill", action="store_true",
                       help="Predict for all feature dates with no prediction yet.")
    args = parser.parse_args()

    results = run(target_date=args.date, backfill=args.backfill)

    if not results:
        print("No predictions written (no feature rows available).")
        return

    print(f"\n{'Date':<14} {'Risk Score':>10} {'Surge?':>8}")
    print("-" * 36)
    for r in results:
        flag = "YES ⚠" if r["surge_predicted"] else "no"
        print(f"{str(r['date']):<14} {r['risk_score']:>10}   {flag}")
    print(f"\n{len(results)} prediction(s) written to predictions table.")


if __name__ == "__main__":
    main()
