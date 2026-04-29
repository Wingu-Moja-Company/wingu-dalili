"""
Alert engine for Wingu Dalili.

Checks today's prediction risk scores against configurable thresholds.
If a threshold is exceeded and no alert has been sent in the past 24 hours
for that disease, fires bilingual SMS and logs to alert_log.

Environment variables:
    MALARIA_ALERT_THRESHOLD   integer 0-100, default 65
    AT_DRY_RUN                set to 'true' to skip real SMS (logs only)

Usage:
    python -m alerts.alert_engine               # check today
    python -m alerts.alert_engine --date 2024-04-21   # check a past date
    python -m alerts.alert_engine --dry-run     # print SMS without sending
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import psycopg2
import psycopg2.extras
from sqlalchemy import create_engine, text

from alerts.sms_sender import SMSResult, render_message, send_alert

logger = logging.getLogger(__name__)

FORECAST_WINDOW_DAYS = 7

DEFAULT_THRESHOLDS = {
    "malaria": 65,
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class AlertDecision:
    disease: str
    risk_score: int
    threshold: int
    should_fire: bool
    reason: str                     # human-readable explanation
    en_message: str = ""
    sw_message: str = ""


@dataclass
class AlertOutcome:
    decision: AlertDecision
    alert_id: Optional[int] = None
    sms_results: list[SMSResult] = None
    logged: bool = False


# ---------------------------------------------------------------------------
# Threshold + rate-limit logic
# ---------------------------------------------------------------------------

def _get_threshold(disease: str) -> int:
    env_key = f"{disease.upper()}_ALERT_THRESHOLD"
    return int(os.environ.get(env_key, DEFAULT_THRESHOLDS.get(disease, 65)))


def _already_alerted_today(conn, disease: str, target_date: date) -> bool:
    """
    Return True if an alert for this disease was already fired within the
    24-hour window ending at midnight of target_date+1.
    Rate limit: one SMS per disease per calendar day.
    """
    window_start = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=timezone.utc)
    window_end   = window_start + timedelta(days=1)

    row = conn.execute(
        text("""
            SELECT COUNT(*) FROM alert_log
            WHERE disease = :disease
              AND alert_timestamp >= :start
              AND alert_timestamp <  :end
        """),
        {"disease": disease, "start": window_start, "end": window_end},
    ).fetchone()
    return row[0] > 0


def _load_prediction(conn, target_date: date, disease: str) -> Optional[int]:
    """Return today's risk_score for the given disease, or None if missing."""
    row = conn.execute(
        text("""
            SELECT risk_score FROM predictions
            WHERE prediction_date = :d AND disease = :disease
            LIMIT 1
        """),
        {"d": target_date, "disease": disease},
    ).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# Decision logic
# ---------------------------------------------------------------------------

def evaluate(
    target_date: date,
    db_url: str,
    diseases: list[str] | None = None,
) -> list[AlertDecision]:
    """
    Evaluate whether alerts should fire for each disease on target_date.
    Does NOT send SMS or write to DB — pure decision logic.
    """
    if diseases is None:
        diseases = list(DEFAULT_THRESHOLDS.keys())

    engine = create_engine(db_url)
    decisions: list[AlertDecision] = []

    with engine.connect() as conn:
        for disease in diseases:
            threshold = _get_threshold(disease)
            risk_score = _load_prediction(conn, target_date, disease)

            if risk_score is None:
                decisions.append(AlertDecision(
                    disease=disease, risk_score=0, threshold=threshold,
                    should_fire=False,
                    reason=f"No prediction row for {target_date} — run predictor first.",
                ))
                continue

            if risk_score < threshold:
                decisions.append(AlertDecision(
                    disease=disease, risk_score=risk_score, threshold=threshold,
                    should_fire=False,
                    reason=f"Risk {risk_score} below threshold {threshold}.",
                ))
                continue

            if _already_alerted_today(conn, disease, target_date):
                decisions.append(AlertDecision(
                    disease=disease, risk_score=risk_score, threshold=threshold,
                    should_fire=False,
                    reason=f"Already alerted for {disease} today (rate limit).",
                ))
                continue

            en_msg = render_message(disease, "en", risk_score, FORECAST_WINDOW_DAYS)
            sw_msg = render_message(disease, "sw", risk_score, FORECAST_WINDOW_DAYS)

            decisions.append(AlertDecision(
                disease=disease, risk_score=risk_score, threshold=threshold,
                should_fire=True,
                reason=f"Risk {risk_score} >= threshold {threshold}. Alert firing.",
                en_message=en_msg,
                sw_message=sw_msg,
            ))

    return decisions


# ---------------------------------------------------------------------------
# Alert log persistence
# ---------------------------------------------------------------------------

def _log_alert(
    decision: AlertDecision,
    sms_results: list[SMSResult],
    target_date: date,
    db_url: str,
) -> int:
    """Insert a row into alert_log and return the new alert id."""
    sms_sent = any(r.success for r in sms_results)
    all_recipients = []
    for r in sms_results:
        all_recipients.extend(r.recipients)

    with psycopg2.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO alert_log
                    (alert_timestamp, disease, risk_score, threshold_used,
                     sms_sent, sms_recipients, dashboard_flagged, chw_tasks_created)
                VALUES
                    (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                datetime.now(timezone.utc),
                decision.disease,
                decision.risk_score,
                decision.threshold,
                sms_sent,
                all_recipients if all_recipients else None,
                True,
                0,          # CHW task creation handled separately
            ))
            alert_id = cur.fetchone()[0]
        conn.commit()

    logger.info("Alert logged: id=%d disease=%s score=%d", alert_id, decision.disease, decision.risk_score)
    return alert_id


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run(
    target_date: date | None = None,
    dry_run: bool = False,
    db_url: str | None = None,
) -> list[AlertOutcome]:
    """
    Full alert pipeline: evaluate → (optionally) send SMS → log to DB.

    Args:
        target_date: Date to evaluate. Defaults to today.
        dry_run:     Print SMS content without calling Africa's Talking or writing to DB.
        db_url:      Postgres URL. Defaults to DATABASE_URL env var.

    Returns:
        List of AlertOutcome (one per disease evaluated).
    """
    url = db_url or os.environ["DATABASE_URL"]
    target_date = target_date or date.today()

    decisions = evaluate(target_date, url)
    outcomes: list[AlertOutcome] = []

    for decision in decisions:
        logger.info(
            "[%s] %s — score=%d threshold=%d fire=%s — %s",
            target_date, decision.disease.upper(),
            decision.risk_score, decision.threshold,
            decision.should_fire, decision.reason,
        )

        if not decision.should_fire:
            outcomes.append(AlertOutcome(decision=decision))
            continue

        sms_results = send_alert(
            disease=decision.disease,
            risk_score=decision.risk_score,
            forecast_window=FORECAST_WINDOW_DAYS,
            dry_run=dry_run,
        )

        alert_id = None
        if not dry_run:
            alert_id = _log_alert(decision, sms_results, target_date, url)

        outcomes.append(AlertOutcome(
            decision=decision,
            alert_id=alert_id,
            sms_results=sms_results,
            logged=not dry_run,
        ))

    return outcomes


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )

    parser = argparse.ArgumentParser(description="Run Wingu Dalili alert engine.")
    parser.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="Evaluate alerts for this date (default: today).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print SMS content without sending or writing to DB.")
    args = parser.parse_args()

    outcomes = run(target_date=args.date, dry_run=args.dry_run)

    print(f"\n{'Disease':<10} {'Score':>6} {'Threshold':>10} {'Fired?':>8}  Reason")
    print("─" * 70)
    for o in outcomes:
        d = o.decision
        fired = "YES ⚠" if d.should_fire else "no"
        print(f"{d.disease:<10} {d.risk_score:>6} {d.threshold:>10} {fired:>8}  {d.reason}")
        if d.should_fire and args.dry_run:
            print(f"\n  [EN] {d.en_message}\n")
            print(f"  [SW] {d.sw_message}\n")
    print()


if __name__ == "__main__":
    main()
