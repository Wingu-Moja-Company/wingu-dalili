"""
Daily pipeline scheduler for Wingu Dalili.

Runs the full ingestion → feature engineering → prediction → alerting sequence.
Designed to be triggered by cron or systemd at 06:00 EAT every day.

Cron entry (add via `crontab -e`):
    0 6 * * * cd /opt/kiliclinic && DATABASE_URL=... /opt/kiliclinic/.venv/bin/python -m ingestion.scheduler >> /var/log/kiliclinic/scheduler.log 2>&1

Systemd timer: see deployment/kiliclinic-scheduler.timer

Usage:
    python -m ingestion.scheduler              # run full pipeline for today
    python -m ingestion.scheduler --dry-run    # skip SMS, still writes to DB
    python -m ingestion.scheduler --step ingest   # run one step only
"""

from __future__ import annotations

import logging
import os
import sys
import traceback
from datetime import date, timedelta
from typing import Callable

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pipeline steps
# ---------------------------------------------------------------------------

def step_ingest() -> None:
    """Fetch today's forecast + yesterday's archive row from Open-Meteo."""
    from ingestion.open_meteo_client import fetch_forecast, fetch_historical, save_to_db

    # Forecast: today + 7 days (for feature look-ahead)
    forecast = fetch_forecast(days_ahead=7)
    save_to_db(forecast)

    # Yesterday's archive row (archive API lags by ~1 day, more accurate than forecast)
    yesterday = date.today() - timedelta(days=1)
    archive = fetch_historical(yesterday, yesterday)
    save_to_db(archive)

    logger.info("Ingest complete — %d forecast + %d archive rows.", len(forecast), len(archive))


def step_features() -> None:
    """Rebuild features for yesterday and today (covers new archive + forecast rows)."""
    from processing.feature_builder import run as build_features

    since = date.today() - timedelta(days=15)   # small buffer to handle rolling windows
    written = build_features(since=since)
    logger.info("Feature build complete — %d rows written.", written)


def step_predict() -> None:
    """Run inference for today. No-op if prediction already exists."""
    from models.predictor import run as predict

    results = predict(target_date=date.today())
    if results:
        r = results[0]
        logger.info(
            "Prediction: date=%s risk_score=%d surge=%s",
            r["date"], r["risk_score"], r["surge_predicted"],
        )
    else:
        logger.warning("No prediction written — check that features exist for today.")


def step_alert(dry_run: bool = False) -> None:
    """Evaluate thresholds and fire SMS if warranted."""
    from alerts.alert_engine import run as alert

    outcomes = alert(dry_run=dry_run)
    for o in outcomes:
        d = o.decision
        if d.should_fire:
            logger.info(
                "ALERT FIRED: disease=%s score=%d alert_id=%s sms_sent=%s",
                d.disease, d.risk_score, o.alert_id,
                any(r.success for r in (o.sms_results or [])),
            )
        else:
            logger.info("No alert: disease=%s — %s", d.disease, d.reason)


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

STEPS: dict[str, Callable] = {
    "ingest":   step_ingest,
    "features": step_features,
    "predict":  step_predict,
    "alert":    step_alert,
}


def run_pipeline(dry_run: bool = False, step: str | None = None) -> bool:
    """
    Run the full daily pipeline (or a single named step).

    Returns True if all steps completed without error.
    """
    if step:
        if step not in STEPS:
            raise ValueError(f"Unknown step '{step}'. Choose from: {list(STEPS)}")
        steps_to_run = {step: STEPS[step]}
    else:
        steps_to_run = STEPS

    success = True
    for name, fn in steps_to_run.items():
        logger.info("─── Step: %s ───", name)
        try:
            if name == "alert":
                fn(dry_run=dry_run)
            else:
                fn()
        except Exception:
            logger.error("Step '%s' failed:\n%s", name, traceback.format_exc())
            success = False
            # Continue remaining steps — a feature failure shouldn't block alerting
            # if yesterday's prediction is still valid.

    return success


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    parser = argparse.ArgumentParser(description="Run the Wingu Dalili daily pipeline.")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Skip real SMS dispatch; still writes predictions and features to DB.",
    )
    parser.add_argument(
        "--step", choices=list(STEPS), metavar="STEP",
        help=f"Run a single step only. Choices: {list(STEPS)}",
    )
    args = parser.parse_args()

    logger.info("Wingu Dalili scheduler starting — date=%s dry_run=%s", date.today(), args.dry_run)
    ok = run_pipeline(dry_run=args.dry_run, step=args.step)

    if ok:
        logger.info("Pipeline complete.")
        sys.exit(0)
    else:
        logger.error("Pipeline finished with errors — check logs above.")
        sys.exit(1)


if __name__ == "__main__":
    main()
