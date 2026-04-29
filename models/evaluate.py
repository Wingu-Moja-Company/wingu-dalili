"""
Model evaluation and metrics logging for Wingu Dalili.

Compares predictions table against actual disease_cases to compute
real-world performance metrics over any date window.

Usage:
    python -m models.evaluate
    python -m models.evaluate --since 2025-01-01
    python -m models.evaluate --disease malaria
"""

from __future__ import annotations

import logging
import os
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sqlalchemy import create_engine, text

logger = logging.getLogger(__name__)


def load_actuals(
    db_url: str,
    disease: str,
    since: date,
    surge_threshold: float,
) -> pd.DataFrame:
    """
    Join predictions against actual 7-day forward case sums to build
    a ground-truth evaluation frame.
    """
    engine = create_engine(db_url)
    sql = text("""
        WITH daily_cases AS (
            SELECT case_date, SUM(case_count) AS cnt
            FROM disease_cases
            WHERE disease = :disease
            GROUP BY case_date
        ),
        forward_7d AS (
            SELECT
                d1.case_date,
                SUM(d2.cnt) AS cases_next_7d
            FROM daily_cases d1
            JOIN daily_cases d2
                ON d2.case_date > d1.case_date
                AND d2.case_date <= d1.case_date + 7
            GROUP BY d1.case_date
        )
        SELECT
            p.prediction_date,
            p.risk_score,
            p.surge_predicted,
            COALESCE(f.cases_next_7d, 0) AS cases_next_7d
        FROM predictions p
        LEFT JOIN forward_7d f ON f.case_date = p.prediction_date
        WHERE p.disease = :disease
          AND p.prediction_date >= :since
        ORDER BY p.prediction_date
    """)
    with engine.connect() as conn:
        df = pd.read_sql(sql, conn, parse_dates=["prediction_date"],
                         params={"disease": disease, "since": since})

    df["actual_surge"] = (df["cases_next_7d"] > surge_threshold).astype(int)
    df["predicted_surge"] = df["surge_predicted"].astype(int)
    return df


def evaluate(
    db_url: str | None = None,
    disease: str = "malaria",
    since: date | None = None,
) -> dict:
    """
    Compute and print evaluation metrics.

    Returns a dict of metrics for programmatic use (e.g. logging to MLflow).
    """
    url = db_url or os.environ["DATABASE_URL"]
    since = since or (date.today() - timedelta(days=365))

    # Load surge threshold from saved model metadata
    try:
        from models.malaria_model import load as load_model
        _, metadata = load_model()
        surge_threshold = metadata["surge_threshold_cases_7d"]
    except FileNotFoundError:
        logger.warning("No saved model found — using default threshold of 200.")
        surge_threshold = 200.0

    df = load_actuals(url, disease, since, surge_threshold)

    if df.empty:
        print("No predictions with matching actuals found.")
        return {}

    y_true = df["actual_surge"].values
    y_pred = df["predicted_surge"].values

    precision = precision_score(y_true, y_pred, zero_division=0)
    recall    = recall_score(y_true, y_pred, zero_division=0)
    f1        = f1_score(y_true, y_pred, zero_division=0)
    cm        = confusion_matrix(y_true, y_pred)

    # Lead-time: days between prediction date and start of actual surge window
    surge_rows = df[df["actual_surge"] == 1]
    caught     = df[(df["actual_surge"] == 1) & (df["predicted_surge"] == 1)]
    missed     = df[(df["actual_surge"] == 1) & (df["predicted_surge"] == 0)]
    false_alarms = df[(df["actual_surge"] == 0) & (df["predicted_surge"] == 1)]

    metrics = {
        "disease":        disease,
        "since":          since.isoformat(),
        "n_days":         len(df),
        "n_surges":       int(y_true.sum()),
        "n_caught":       len(caught),
        "n_missed":       len(missed),
        "n_false_alarms": len(false_alarms),
        "precision":      round(precision, 4),
        "recall":         round(recall, 4),
        "f1":             round(f1, 4),
        "surge_threshold_cases_7d": surge_threshold,
    }

    # Print report
    print(f"\n{'='*60}")
    print(f"  EVALUATION: {disease.upper()} model  (since {since})")
    print(f"{'='*60}")
    print(f"  Days evaluated:  {metrics['n_days']}")
    print(f"  Actual surges:   {metrics['n_surges']}  "
          f"(>{surge_threshold:.0f} cases/7d)")
    print(f"  Caught:          {metrics['n_caught']}")
    print(f"  Missed:          {metrics['n_missed']}")
    print(f"  False alarms:    {metrics['n_false_alarms']}")
    print()
    print(f"  Precision:  {precision:.3f}")
    print(f"  Recall:     {recall:.3f}   ← optimise this (catching surges)")
    print(f"  F1:         {f1:.3f}")
    print()
    print("  Confusion matrix:")
    print(f"    TN={cm[0,0]:4d}  FP={cm[0,1]:4d}")
    print(f"    FN={cm[1,0]:4d}  TP={cm[1,1]:4d}")
    print(f"{'='*60}\n")

    return metrics


def main() -> None:
    import argparse

    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    parser = argparse.ArgumentParser(description="Evaluate model predictions against actuals.")
    parser.add_argument("--disease", default="malaria", choices=["malaria"])
    parser.add_argument("--since", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="Evaluate from this date (default: last 365 days).")
    args = parser.parse_args()

    evaluate(disease=args.disease, since=args.since)


if __name__ == "__main__":
    main()
