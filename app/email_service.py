
import json
import logging
import urllib.error
import urllib.request

from app.config import settings


logger = logging.getLogger(__name__)


BREVO_EMAIL_API_URL = "https://api.brevo.com/v3/smtp/email"


def send_email(
    recipient: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
    sender_email: str | None = None,
    sender_name: str | None = None,
) -> None:
    """
    Send transactional email through Brevo HTTPS API.
    Uses HTTPS port 443 instead of SMTP ports.
    """

    if not settings.brevo_api_key:
        logger.error(
            "Email delivery configuration error: BREVO_API_KEY is missing"
        )
        raise RuntimeError("BREVO_API_KEY is not configured")

    if not (sender_email or settings.smtp_from_email):
        logger.error(
            "Email delivery configuration error: SMTP_FROM_EMAIL is missing"
        )
        raise RuntimeError("SMTP_FROM_EMAIL is not configured")

    payload = {
        "sender": {
            "name": sender_name or settings.smtp_from_name,
            "email": sender_email or settings.smtp_from_email,
        },
        "to": [
            {
                "email": recipient,
            }
        ],
        "subject": subject,
        "textContent": text_body,
    }

    if html_body:
        payload["htmlContent"] = html_body

    request_data = json.dumps(payload).encode("utf-8")

    request = urllib.request.Request(
        url=BREVO_EMAIL_API_URL,
        data=request_data,
        headers={
            "accept": "application/json",
            "api-key": settings.brevo_api_key,
            "content-type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=settings.smtp_timeout_seconds,
        ) as response:

            if not 200 <= response.status < 300:
                raise RuntimeError(
                    f"Brevo API returned HTTP {response.status}"
                )

            logger.info(
                "NOVA email accepted by Brevo API"
            )

    except urllib.error.HTTPError as error:
        try:
            error_details = error.read().decode(
                "utf-8",
                errors="replace",
            )
        except Exception:
            error_details = "No response details available"

        logger.error(
            "Brevo API rejected email. HTTP status: %s. Response: %s",
            error.code,
            error_details[:1000],
        )

        raise RuntimeError(
            f"Brevo API rejected the email (HTTP {error.code})"
        ) from error

    except (urllib.error.URLError, TimeoutError, OSError) as error:
        logger.exception(
            "NOVA Brevo API connection failed"
        )

        raise RuntimeError(
            "Could not connect to Brevo API"
        ) from error
