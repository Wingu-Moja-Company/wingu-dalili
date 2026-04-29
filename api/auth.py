"""
API key authentication for Wingu Dalili.

Protected routes require an X-API-Key header matching API_KEY in the environment.
The /predictions/public/metrics and /health endpoints are intentionally unauthenticated.

Usage:
    # In any route that should be protected:
    from api.auth import require_api_key

    @router.get("/alerts")
    def get_alerts(db=Depends(get_db), _=Depends(require_api_key)):
        ...

Generating a key:
    python -c "import secrets; print(secrets.token_urlsafe(32))"
"""

from __future__ import annotations

import hmac
import logging
import os

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

logger = logging.getLogger(__name__)

_API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)


def _get_configured_key() -> str:
    key = os.environ.get("API_KEY", "")
    if not key:
        raise RuntimeError(
            "API_KEY environment variable is not set. "
            "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
    return key


def require_api_key(api_key: str | None = Security(_API_KEY_HEADER)) -> str:
    """
    FastAPI dependency — raises 401 if the X-API-Key header is missing or wrong.
    Uses constant-time comparison to prevent timing attacks.
    """
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API key. Provide X-API-Key header.",
        )

    configured_key = _get_configured_key()

    # hmac.compare_digest prevents timing-based key enumeration
    if not hmac.compare_digest(api_key.encode(), configured_key.encode()):
        logger.warning("Invalid API key attempt.")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid API key.",
        )

    return api_key
