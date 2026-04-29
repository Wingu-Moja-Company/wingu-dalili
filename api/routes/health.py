"""
GET /health — system status, last ingestion time, model version.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.db import get_db
from api.schemas import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)):
    try:
        last_ingestion = db.execute(
            text("SELECT MAX(created_at) FROM climate_observations")
        ).scalar()

        model_version = db.execute(
            text("""
                SELECT model_version FROM predictions
                ORDER BY created_at DESC LIMIT 1
            """)
        ).scalar()

        db_reachable = True
    except Exception:
        last_ingestion = None
        model_version = None
        db_reachable = False

    return HealthResponse(
        status="ok" if db_reachable else "degraded",
        last_ingestion=last_ingestion,
        model_version=model_version,
        db_reachable=db_reachable,
    )
