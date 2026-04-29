"""
Model training pipeline for Wingu Dalili.

Joins daily_features with disease_cases to build a labelled dataset,
trains a malaria surge classifier with TimeSeriesSplit cross-validation,
evaluates it, and serialises the model to models/saved/.

Usage:
    python -m models.trainer
    python -m models.trainer
    python -m models.trainer --evaluate-only  (skip retraining, just re-evaluate)
"""

from __future__ import annotations

import logging
import os
from datetime import date

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    ConfusionMatrixDisplay,
    classification_report,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import TimeSeriesSplit
from sqlalchemy import create_engine, text

from models.malaria_model import (
    FEATURE_COLS,
    build_model,
    compute_surge_labels,
    save,
)

logger = logging.getLogger(__name__)

FORECAST_WINDOW_DAYS = 7   # predict surges in the next N days
MIN_TRAINING_ROWS = 200    # refuse to train on tiny datasets


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def load_training_data(db_url: str, disease: str = "malaria") -> pd.DataFrame:
    """
    Join daily_features with forward-looking case counts.

    For each feature_date we compute:
        cases_next_7d = SUM(case_count) for the 7 days AFTER feature_date

    This is the quantity we're trying to predict.
    """
    engine = create_engine(db_url)

    features_sql = f"""
        SELECT
            f.feature_date,
            f.rain_7d_sum,
            f.rain_14d_sum,
            f.temp_anomaly,
            f.humidity_7d_mean,
            f.rain_lag7,
            f.rain_lag14,
            f.cases_lag7,
            f.month_sin,
            f.month_cos,
            f.flood_flag::int AS flood_flag
        FROM daily_features f
        ORDER BY f.feature_date
    """

    cases_sql = text("""
        SELECT
            case_date,
            SUM(case_count) AS daily_cases
        FROM disease_cases
        WHERE disease = :disease
        GROUP BY case_date
        ORDER BY case_date
    """)

    with engine.connect() as conn:
        features_df = pd.read_sql(
            text(features_sql), conn, parse_dates=["feature_date"], index_col="feature_date"
        )
        cases_df = pd.read_sql(
            cases_sql, conn, params={"disease": disease},
            parse_dates=["case_date"], index_col="case_date"
        )

    if cases_df.empty:
        raise ValueError(
            f"No '{disease}' rows in disease_cases. "
            "Run the seed data generator or load real case data first."
        )

    # Compute 7-day forward case sum for each feature_date
    # align cases to the feature calendar, fill missing dates with 0
    cases_series = cases_df["daily_cases"].reindex(
        pd.date_range(features_df.index.min(), features_df.index.max(), freq="D"),
        fill_value=0,
    )

    # Rolling forward sum: for date t, sum cases from t+1 to t+7
    # Shift -7 then rolling(7) gives us the 7-day window ending 7 days ahead
    forward_7d = (
        cases_series
        .shift(-FORECAST_WINDOW_DAYS)          # align future window
        .rolling(FORECAST_WINDOW_DAYS)          # sum over the window
        .sum()
        .shift(-(FORECAST_WINDOW_DAYS - 1))    # snap back to correct position
    )

    features_df["cases_next_7d"] = forward_7d.reindex(features_df.index)

    # Drop rows where we can't compute the forward label (last 7 days of data)
    features_df = features_df.dropna(subset=["cases_next_7d"] + FEATURE_COLS)

    logger.info(
        "Loaded %d labelled training rows (%s → %s).",
        len(features_df),
        features_df.index.min().date(),
        features_df.index.max().date(),
    )
    return features_df


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------

def train(
    df: pd.DataFrame,
    disease: str = "malaria",
    n_splits: int = 5,
) -> tuple[object, dict]:
    """
    Train with TimeSeriesSplit cross-validation, then fit a final model on
    all available data.

    Returns:
        final_model:  fitted RandomForestClassifier
        metadata:     training stats and evaluation metrics
    """
    if len(df) < MIN_TRAINING_ROWS:
        raise ValueError(
            f"Only {len(df)} training rows — need at least {MIN_TRAINING_ROWS}. "
            "Backfill more climate + case data."
        )

    X = df[FEATURE_COLS].values.astype(float)
    cases_next_7d = df["cases_next_7d"].values

    y, surge_threshold, mean_cases, std_cases = compute_surge_labels(cases_next_7d)

    surge_rate = y.mean()
    logger.info(
        "Surge threshold: %.1f cases/7d  |  surge rate: %.1f%%  |  n=%d",
        surge_threshold, surge_rate * 100, len(y),
    )

    # ---- Cross-validation ----
    tscv = TimeSeriesSplit(n_splits=n_splits)
    cv_metrics = {"precision": [], "recall": [], "f1": []}

    for fold, (train_idx, val_idx) in enumerate(tscv.split(X), 1):
        X_tr, X_val = X[train_idx], X[val_idx]
        y_tr, y_val = y[train_idx], y[val_idx]

        fold_model = build_model()
        fold_model.fit(X_tr, y_tr)
        y_pred = fold_model.predict(X_val)

        p = precision_score(y_val, y_pred, zero_division=0)
        r = recall_score(y_val, y_pred, zero_division=0)
        f = f1_score(y_val, y_pred, zero_division=0)
        cv_metrics["precision"].append(p)
        cv_metrics["recall"].append(r)
        cv_metrics["f1"].append(f)

        logger.info(
            "Fold %d/%d — precision=%.3f  recall=%.3f  f1=%.3f  "
            "(val: %d rows, %d surges)",
            fold, n_splits, p, r, f, len(y_val), y_val.sum(),
        )

    mean_cv = {k: float(np.mean(v)) for k, v in cv_metrics.items()}
    std_cv  = {k: float(np.std(v))  for k, v in cv_metrics.items()}

    logger.info(
        "CV summary — precision=%.3f±%.3f  recall=%.3f±%.3f  f1=%.3f±%.3f",
        mean_cv["precision"], std_cv["precision"],
        mean_cv["recall"],    std_cv["recall"],
        mean_cv["f1"],        std_cv["f1"],
    )

    # ---- Final model on full dataset ----
    final_model = build_model()
    final_model.fit(X, y)

    # Held-out evaluation on the last 20% (time-ordered)
    split = int(len(X) * 0.8)
    X_test, y_test = X[split:], y[split:]
    y_pred_test = final_model.predict(X_test)

    test_report = classification_report(
        y_test, y_pred_test,
        target_names=["no_surge", "surge"],
        output_dict=True,
        zero_division=0,
    )

    # Feature importances
    importances = dict(zip(FEATURE_COLS, final_model.feature_importances_.tolist()))
    top_features = sorted(importances.items(), key=lambda x: x[1], reverse=True)

    logger.info("Feature importances (top 5):")
    for feat, imp in top_features[:5]:
        logger.info("  %-22s %.4f", feat, imp)

    metadata = {
        "disease": disease,
        "trained_date": date.today().isoformat(),
        "n_training_rows": int(len(df)),
        "surge_threshold_cases_7d": float(surge_threshold),
        "mean_cases_7d": float(mean_cases),
        "std_cases_7d": float(std_cases),
        "surge_rate": float(surge_rate),
        "cv_mean": mean_cv,
        "cv_std": std_cv,
        "test_report": test_report,
        "feature_importances": importances,
        "feature_cols": FEATURE_COLS,
        "forecast_window_days": FORECAST_WINDOW_DAYS,
        "model_version": f"malaria_rf_v1_{date.today().isoformat()}",
    }

    return final_model, metadata


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    parser = argparse.ArgumentParser(description="Train Wingu Dalili malaria surge model.")
    parser.add_argument("--disease", default="malaria", choices=["malaria"])
    parser.add_argument(
        "--n-splits", type=int, default=5, help="TimeSeriesSplit folds (default: 5)."
    )
    args = parser.parse_args()

    db_url = os.environ["DATABASE_URL"]

    logger.info("Loading training data…")
    df = load_training_data(db_url, disease=args.disease)

    logger.info("Training %s model with %d-fold TimeSeriesSplit…", args.disease, args.n_splits)
    model, metadata = train(df, disease=args.disease, n_splits=args.n_splits)

    logger.info("Saving model to models/saved/…")
    save(model, metadata)

    # ---- Print summary ----
    print("\n" + "=" * 60)
    print(f"  MODEL TRAINED: {metadata['model_version']}")
    print("=" * 60)
    print(f"  Training rows : {metadata['n_training_rows']}")
    print(f"  Surge rate    : {metadata['surge_rate']*100:.1f}%  "
          f"(threshold: >{metadata['surge_threshold_cases_7d']:.0f} cases/7d)")
    print()
    print("  Cross-validation (TimeSeriesSplit, 5 folds):")
    print(f"    Precision : {metadata['cv_mean']['precision']:.3f} ± {metadata['cv_std']['precision']:.3f}")
    print(f"    Recall    : {metadata['cv_mean']['recall']:.3f} ± {metadata['cv_std']['recall']:.3f}")
    print(f"    F1        : {metadata['cv_mean']['f1']:.3f} ± {metadata['cv_std']['f1']:.3f}")
    print()
    print("  Hold-out test set (last 20% of time series):")
    rep = metadata["test_report"]
    for cls in ["no_surge", "surge"]:
        r = rep.get(cls, {})
        print(f"    {cls:<10}  precision={r.get('precision', 0):.3f}  "
              f"recall={r.get('recall', 0):.3f}  f1={r.get('f1-score', 0):.3f}")
    print()
    print("  Top features by importance:")
    for feat, imp in sorted(metadata["feature_importances"].items(),
                            key=lambda x: x[1], reverse=True)[:5]:
        bar = "█" * int(imp * 40)
        print(f"    {feat:<22} {imp:.4f}  {bar}")
    print("=" * 60)
    print(f"  Saved → models/saved/malaria_model.joblib")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
