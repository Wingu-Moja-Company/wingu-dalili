"""
Africa's Talking SMS integration for Wingu Dalili.

Sends bilingual (English + Swahili) alerts to Khairat Hospital staff.
Reads templates from alerts/templates/ and populates {risk_score} / {forecast_window}.

Environment variables required:
    AT_USERNAME       Africa's Talking username
    AT_API_KEY        Africa's Talking API key
    AT_SENDER_ID      Sender ID (e.g. "Wingu Dalili")
    ALERT_RECIPIENTS_EN  Comma-separated phone numbers for English SMS
    ALERT_RECIPIENTS_SW  Comma-separated phone numbers for Swahili SMS

Set AT_SANDBOX=true to use the Africa's Talking sandbox (no real SMS sent).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"


# ---------------------------------------------------------------------------
# Template loading
# ---------------------------------------------------------------------------

def _load_template(disease: str, lang: str) -> str:
    path = TEMPLATES_DIR / f"{disease}_{lang}.txt"
    if not path.exists():
        raise FileNotFoundError(f"SMS template not found: {path}")
    return path.read_text().strip()


def render_message(disease: str, lang: str, risk_score: int, forecast_window: int = 7) -> str:
    template = _load_template(disease, lang)
    return template.format(risk_score=risk_score, forecast_window=forecast_window)


# ---------------------------------------------------------------------------
# Africa's Talking client
# ---------------------------------------------------------------------------

@dataclass
class SMSResult:
    lang: str
    recipients: list[str]
    message: str
    success: bool
    response: dict | None = None
    error: str | None = None


def _get_recipients(lang: str) -> list[str]:
    env_key = f"ALERT_RECIPIENTS_{lang.upper()}"
    raw = os.environ.get(env_key, "")
    return [r.strip() for r in raw.split(",") if r.strip()]


def send_alert(
    disease: str,
    risk_score: int,
    forecast_window: int = 7,
    dry_run: bool = False,
) -> list[SMSResult]:
    """
    Send bilingual SMS alert for the given disease and risk score.

    Args:
        disease:         disease name (currently 'malaria')
        risk_score:      0–100 integer risk score
        forecast_window: days ahead the prediction covers
        dry_run:         if True, logs the message but does not call the API

    Returns:
        List of SMSResult (one per language).
    """
    results: list[SMSResult] = []

    for lang in ("en", "sw"):
        recipients = _get_recipients(lang)
        if not recipients:
            logger.warning("No recipients configured for lang=%s (set ALERT_RECIPIENTS_%s)", lang, lang.upper())
            continue

        message = render_message(disease, lang, risk_score, forecast_window)

        if dry_run:
            logger.info(
                "[DRY RUN] Would send %s SMS to %s:\n%s",
                lang.upper(), recipients, message,
            )
            results.append(SMSResult(lang=lang, recipients=recipients,
                                     message=message, success=True,
                                     response={"dry_run": True}))
            continue

        try:
            import africastalking
            username = os.environ["AT_USERNAME"]
            api_key = os.environ["AT_API_KEY"]
            sender_id = os.environ.get("AT_SENDER_ID", "Wingu Dalili")

            africastalking.initialize(username, api_key)
            sms = africastalking.SMS

            response = sms.send(message, recipients, sender_id=sender_id)
            logger.info("SMS sent (%s): %s", lang, response)
            results.append(SMSResult(lang=lang, recipients=recipients,
                                     message=message, success=True,
                                     response=response))

        except ImportError:
            logger.error(
                "africastalking package not installed. "
                "Run: pip install africastalking"
            )
            results.append(SMSResult(lang=lang, recipients=recipients,
                                     message=message, success=False,
                                     error="africastalking not installed"))

        except Exception as exc:
            logger.error("Failed to send %s SMS: %s", lang, exc)
            results.append(SMSResult(lang=lang, recipients=recipients,
                                     message=message, success=False,
                                     error=str(exc)))

    return results
