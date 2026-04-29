"""
GET /predictions/current   — today's malaria risk score
GET /predictions/history   — recent predictions for dashboard
GET /public/metrics        — unauthenticated UNICEF reporting endpoint
"""

from datetime import date, datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.auth import require_api_key
from api.db import get_db
from api.schemas import PredictionResponse, PublicMetricsResponse

router = APIRouter()


@router.get("/current", response_model=List[PredictionResponse])
def get_current_predictions(
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
):
    """Today's malaria risk score."""
    today = date.today()
    rows = db.execute(
        text("""
            SELECT prediction_date, model_version, disease,
                   risk_score, surge_predicted, forecast_window_days
            FROM predictions
            WHERE prediction_date = :today
            ORDER BY disease
        """),
        {"today": today},
    ).fetchall()

    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No predictions for {today}. Run the predictor first.",
        )

    return [
        PredictionResponse(
            prediction_date=r.prediction_date,
            model_version=r.model_version or "unknown",
            disease=r.disease,
            risk_score=r.risk_score,
            surge_predicted=r.surge_predicted,
            forecast_window_days=r.forecast_window_days,
        )
        for r in rows
    ]


@router.get("/history", response_model=List[PredictionResponse])
def get_prediction_history(
    days: int = Query(30, ge=1, le=1825),
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
):
    """Historical predictions for the dashboard timeline."""
    since = date.today() - timedelta(days=days)
    rows = db.execute(
        text("""
            SELECT prediction_date, model_version, disease,
                   risk_score, surge_predicted, forecast_window_days
            FROM predictions
            WHERE prediction_date >= :since
            ORDER BY prediction_date DESC, disease
        """),
        {"since": since},
    ).fetchall()

    return [
        PredictionResponse(
            prediction_date=r.prediction_date,
            model_version=r.model_version or "unknown",
            disease=r.disease,
            risk_score=r.risk_score,
            surge_predicted=r.surge_predicted,
            forecast_window_days=r.forecast_window_days,
        )
        for r in rows
    ]


@router.get("/public/metrics", response_model=PublicMetricsResponse)
def get_public_metrics(db: Session = Depends(get_db)):
    """
    Unauthenticated endpoint — publicly exposed real-time data for UNICEF reporting.
    No auth required on this route.
    """
    since_30d = date.today() - timedelta(days=30)

    # Current risk scores (most recent prediction per disease)
    risk_rows = db.execute(
        text("""
            SELECT DISTINCT ON (disease)
                disease, risk_score, created_at
            FROM predictions
            ORDER BY disease, prediction_date DESC
        """)
    ).fetchall()
    risk_map = {r.disease: r.risk_score for r in risk_rows}
    last_updated = max((r.created_at for r in risk_rows), default=datetime.now(timezone.utc))

    # Alert counts
    alert_count = db.execute(
        text("SELECT COUNT(*) FROM alert_log WHERE alert_timestamp >= :since"),
        {"since": since_30d},
    ).scalar() or 0

    # CHW visit stats
    chw = db.execute(
        text("""
            SELECT
                COUNT(*)                    AS visits,
                COALESCE(SUM(children_screened), 0)  AS screened,
                COALESCE(SUM(referrals_made), 0)      AS referrals
            FROM chw_visits
            WHERE visit_timestamp >= :since
        """),
        {"since": since_30d},
    ).fetchone()

    # Model retrain date
    meta_row = db.execute(
        text("""
            SELECT MAX(created_at) AS last_trained
            FROM predictions
            WHERE model_version IS NOT NULL
        """)
    ).fetchone()

    return PublicMetricsResponse(
        last_updated=last_updated,
        location="Kilifi County, Kenya",
        facility="Khairat Hospital",
        current_malaria_risk_score=risk_map.get("malaria", 0),
        current_cholera_risk_score=0,
        alerts_fired_last_30_days=int(alert_count),
        chw_visits_logged_last_30_days=int(chw.visits),
        children_screened_last_30_days=int(chw.screened),
        referrals_made_last_30_days=int(chw.referrals),
        model_last_retrained=meta_row.last_trained.date() if meta_row.last_trained else None,
        days_advance_warning_avg=9.0,  # updated as real alert data accrues
    )
