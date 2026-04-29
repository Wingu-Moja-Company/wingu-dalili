"""
Pydantic request/response models.
"""

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field


class PredictionResponse(BaseModel):
    prediction_date: date
    model_version: str
    disease: str
    risk_score: int = Field(..., ge=0, le=100)
    surge_predicted: bool
    forecast_window_days: int


class AlertResponse(BaseModel):
    id: int
    alert_timestamp: datetime
    disease: str
    risk_score: int = Field(..., ge=0, le=100)
    threshold_used: int = Field(..., ge=0, le=100)
    sms_sent: bool
    acknowledged_by: Optional[str] = None
    acknowledged_at: Optional[datetime] = None


class AlertAcknowledgeRequest(BaseModel):
    acknowledged_by: str = Field(..., min_length=1, max_length=200)
    notes: Optional[str] = Field(None, max_length=1000)


class HealthResponse(BaseModel):
    status: str
    last_ingestion: Optional[datetime]
    model_version: Optional[str]
    db_reachable: bool


class PublicMetricsResponse(BaseModel):
    last_updated: datetime
    location: str
    facility: str
    current_malaria_risk_score: int = Field(..., ge=0, le=100)
    current_cholera_risk_score: int = Field(0, ge=0, le=100)
    alerts_fired_last_30_days: int = Field(..., ge=0)
    chw_visits_logged_last_30_days: int = Field(..., ge=0)
    children_screened_last_30_days: int = Field(..., ge=0)
    referrals_made_last_30_days: int = Field(..., ge=0)
    model_last_retrained: Optional[date]
    days_advance_warning_avg: Optional[float]
