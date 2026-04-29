"""
Apache Superset configuration for Wingu Dalili.
Place this file at PYTHONPATH/superset_config.py inside the Superset container.
"""

import os

SQLALCHEMY_DATABASE_URI = os.environ.get(
    "DATABASE_URL", "postgresql://kiliclinic:password@db:5432/kiliclinic"
)

# Secret key — MUST be set via SUPERSET_SECRET_KEY env var; no insecure default
_secret = os.environ.get("SUPERSET_SECRET_KEY", "")
if not _secret:
    raise RuntimeError(
        "SUPERSET_SECRET_KEY environment variable is not set. "
        "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
    )
SECRET_KEY = _secret

WTF_CSRF_ENABLED = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = True    # enforce HTTPS in production
SESSION_COOKIE_HTTPONLY = True

PUBLIC_ROLE_LIKE = "Gamma"
