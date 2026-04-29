"""
GET  /alerts              — recent alerts
POST /alerts/{id}/acknowledge — nurse acknowledges an alert
"""

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.auth import require_api_key
from api.db import get_db
from api.schemas import AlertAcknowledgeRequest, AlertResponse

router = APIRouter()


@router.get("", response_model=List[AlertResponse])
def get_alerts(
    limit: int = Query(10, ge=1, le=200),
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
):
    rows = db.execute(
        text("""
            SELECT id, alert_timestamp, disease, risk_score,
                   threshold_used, sms_sent, acknowledged_by, acknowledged_at
            FROM alert_log
            ORDER BY alert_timestamp DESC
            LIMIT :limit
        """),
        {"limit": limit},
    ).fetchall()

    return [
        AlertResponse(
            id=r.id,
            alert_timestamp=r.alert_timestamp,
            disease=r.disease,
            risk_score=r.risk_score,
            threshold_used=r.threshold_used,
            sms_sent=r.sms_sent or False,
            acknowledged_by=r.acknowledged_by,
            acknowledged_at=r.acknowledged_at,
        )
        for r in rows
    ]


@router.post("/{alert_id}/acknowledge")
def acknowledge_alert(
    alert_id: int,
    body: AlertAcknowledgeRequest,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
):
    result = db.execute(
        text("""
            UPDATE alert_log
            SET acknowledged_by = :by,
                acknowledged_at = :at,
                notes = COALESCE(:notes, notes)
            WHERE id = :id
            RETURNING id
        """),
        {
            "by":    body.acknowledged_by,
            "at":    datetime.now(timezone.utc),
            "notes": body.notes,
            "id":    alert_id,
        },
    ).fetchone()
    db.commit()

    if result is None:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found.")

    return {"acknowledged": True, "alert_id": alert_id}
