"""
Malaria surge prediction model.

Target variable:
    cases_next_7d > mean_cases + 1.5 * std_cases  →  surge_flag (1/0)

A surge is a rare event — class_weight='balanced' is critical.
Optimise for recall (catching surges) over precision (false alarms are cheap;
missed surges cost lives and stock-outs).
"""

from __future__ import annotations

import os
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier

SAVED_DIR = Path(__file__).parent / "saved"
MODEL_PATH = SAVED_DIR / "malaria_model.joblib"
METADATA_PATH = SAVED_DIR / "malaria_model_meta.joblib"

FEATURE_COLS = [
    "rain_7d_sum",
    "rain_14d_sum",
    "temp_anomaly",
    "humidity_7d_mean",
    "rain_lag7",
    "rain_lag14",
    "cases_lag7",
    "month_sin",
    "month_cos",
    "flood_flag",
]

# Surge threshold: mean + k * std of 7-day forward case sum
SURGE_K = 1.5


def build_model() -> RandomForestClassifier:
    return RandomForestClassifier(
        n_estimators=200,
        max_depth=10,
        class_weight="balanced",   # surges are rare — don't let majority class dominate
        random_state=42,
        n_jobs=-1,
    )


def compute_surge_labels(
    cases_7d_forward: np.ndarray,
) -> tuple[np.ndarray, float, float]:
    """
    Convert raw 7-day forward case totals into binary surge labels.

    Returns:
        labels:    binary array (1 = surge, 0 = no surge)
        threshold: the case count above which a surge is declared
        mean, std: population statistics used (saved in metadata)
    """
    mean = float(np.mean(cases_7d_forward))
    std  = float(np.std(cases_7d_forward))
    threshold = mean + SURGE_K * std
    labels = (cases_7d_forward > threshold).astype(int)
    return labels, threshold, mean, std


def save(model: RandomForestClassifier, metadata: dict) -> None:
    SAVED_DIR.mkdir(exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    joblib.dump(metadata, METADATA_PATH)


def load() -> tuple[RandomForestClassifier, dict]:
    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"No saved model at {MODEL_PATH}. Run trainer.py first."
        )
    model    = joblib.load(MODEL_PATH)
    metadata = joblib.load(METADATA_PATH)
    return model, metadata


def predict_risk_score(
    model: RandomForestClassifier,
    feature_row: np.ndarray,
) -> tuple[int, bool]:
    """
    Run inference on a single feature row.

    Returns:
        risk_score:      0-100 integer (probability of surge × 100)
        surge_predicted: True if model predicts a surge
    """
    proba = model.predict_proba(feature_row.reshape(1, -1))[0]
    surge_class_idx = list(model.classes_).index(1)
    surge_prob = float(proba[surge_class_idx])
    risk_score = round(surge_prob * 100)
    surge_predicted = model.predict(feature_row.reshape(1, -1))[0] == 1
    return risk_score, surge_predicted
