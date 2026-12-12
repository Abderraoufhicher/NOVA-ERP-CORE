"""Brevo-backed RFQ email fallback for NOVA procurement.

When Outlook (Microsoft Graph) is not configured on Render, the RFQ issue
flow currently raises DeliveryNotConfigured and nothing is sent. This module
provides a single entry point that picks the first available channel:

    1. Microsoft Graph (Outlook)  — preferred, if configured
    2. Brevo HTTPS API            — fallback, using the existing
                                    app/email_service.send_email()

Usage inside the RFQ issue endpoint:

    from app.procurement.email_fallback import send_rfq_email

    message_id = send_rfq_email(recipient=email, subject=subject, body=body)
    # Raises DeliveryNotConfigured when NO channel is configured,
    # and DeliveryFailed when the chosen provider rejects the message.
"""
from __future__ import annotations

import logging

from app.config import settings
from app.email_service import send_email as send_brevo_email
from app.procurement.communications import (
    DeliveryFailed,
    DeliveryNotConfigured,
    integration_readiness,
    send_outlook_rfq,
)

logger = logging.getLogger(__name__)


def brevo_ready() -> bool:
    return bool(settings.brevo_api_key and settings.smtp_from_email)


def available_channels() -> dict:
    ready = integration_readiness()
    return {
        "outlook": ready["outlook"],
        "brevo": brevo_ready(),
    }


def send_rfq_email(recipient: str, subject: str, body: str, sender_email: str | None = None, sender_name: str | None = None) -> str:
    """Send an RFQ email via Outlook, falling back to Brevo.

    Returns the provider reference string on success.
    """
    channels = available_channels()

    # An explicitly selected company sender must be used through Brevo.
    if sender_email:
        if not settings.brevo_api_key:
            raise DeliveryNotConfigured("Brevo is required for company-selected sender addresses")
        try:
            send_brevo_email(
                recipient=recipient, subject=subject, text_body=body,
                html_body=body.replace("\n", "<br>"),
                sender_email=sender_email, sender_name=sender_name,
            )
            return "brevo-accepted"
        except RuntimeError as exc:
            raise DeliveryFailed(str(exc)) from exc

    if channels["outlook"]:
        try:
            return send_outlook_rfq(recipient, subject, body)
        except (DeliveryFailed, DeliveryNotConfigured) as exc:
            logger.warning(
                "Outlook RFQ delivery failed, trying Brevo fallback: %s", exc
            )

    if channels["brevo"]:
        try:
            send_brevo_email(
                recipient=recipient,
                subject=subject,
                text_body=body,
                html_body=body.replace("\n", "<br>"),
            )
            return "brevo-accepted"
        except RuntimeError as exc:
            raise DeliveryFailed(str(exc)) from exc

    raise DeliveryNotConfigured(
        "No RFQ email channel is configured. Set MS_GRAPH_* or "
        "BREVO_API_KEY + SMTP_FROM_EMAIL in the Render environment."
    )
