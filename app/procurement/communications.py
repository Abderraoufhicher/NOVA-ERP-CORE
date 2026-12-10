"""Secure outbound supplier messaging through Microsoft Graph and WhatsApp Cloud API."""
from __future__ import annotations

import httpx

from app.config import settings


class DeliveryNotConfigured(RuntimeError):
    pass


class DeliveryFailed(RuntimeError):
    pass


def integration_readiness() -> dict:
    return {
        "outlook": bool(settings.ms_graph_tenant_id and settings.ms_graph_client_id and settings.ms_graph_client_secret and settings.ms_graph_sender_email),
        "brevo": bool(settings.brevo_api_key and settings.smtp_from_email),
        "whatsapp": bool(settings.whatsapp_cloud_api_token and settings.whatsapp_phone_number_id and settings.whatsapp_rfq_template_name),
        "agents": bool(settings.procurement_agent_gateway_url and settings.procurement_agent_gateway_token),
    }


def _safe_error(response: httpx.Response) -> str:
    # Do not persist provider response bodies: they can contain recipient data.
    return f"Provider returned HTTP {response.status_code}"


def send_outlook_rfq(recipient: str, subject: str, body: str) -> str:
    if not integration_readiness()["outlook"]:
        raise DeliveryNotConfigured("Outlook integration is not configured")
    token_url = f"https://login.microsoftonline.com/{settings.ms_graph_tenant_id}/oauth2/v2.0/token"
    with httpx.Client(timeout=25) as client:
        token_response = client.post(token_url, data={
            "client_id": settings.ms_graph_client_id,
            "client_secret": settings.ms_graph_client_secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        })
        if token_response.is_error:
            raise DeliveryFailed("Microsoft identity authentication failed")
        access_token = token_response.json().get("access_token")
        if not access_token:
            raise DeliveryFailed("Microsoft identity did not return an access token")
        response = client.post(
            f"https://graph.microsoft.com/v1.0/users/{settings.ms_graph_sender_email}/sendMail",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "message": {
                    "subject": subject,
                    "body": {"contentType": "Text", "content": body},
                    "toRecipients": [{"emailAddress": {"address": recipient}}],
                },
                "saveToSentItems": True,
            },
        )
        if response.is_error:
            raise DeliveryFailed(_safe_error(response))
        return response.headers.get("request-id", "accepted")


def send_whatsapp_rfq(recipient: str, rfq_number: str, title: str, closing_date: str) -> str:
    if not integration_readiness()["whatsapp"]:
        raise DeliveryNotConfigured("WhatsApp Business integration is not configured")
    phone = "".join(ch for ch in recipient if ch.isdigit())
    if len(phone) < 8:
        raise DeliveryFailed("Supplier WhatsApp number is invalid; use international format")
    url = f"https://graph.facebook.com/{settings.whatsapp_api_version}/{settings.whatsapp_phone_number_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": phone,
        "type": "template",
        "template": {
            "name": settings.whatsapp_rfq_template_name,
            "language": {"code": settings.whatsapp_rfq_template_language},
            "components": [{
                "type": "body",
                "parameters": [
                    {"type": "text", "text": rfq_number},
                    {"type": "text", "text": title[:200]},
                    {"type": "text", "text": closing_date or "As stated in the RFQ"},
                ],
            }],
        },
    }
    with httpx.Client(timeout=25) as client:
        response = client.post(url, headers={"Authorization": f"Bearer {settings.whatsapp_cloud_api_token}"}, json=payload)
        if response.is_error:
            raise DeliveryFailed(_safe_error(response))
        messages = response.json().get("messages") or []
        return str(messages[0].get("id", "accepted")) if messages else "accepted"


def start_agent_team(company_id: str, purchase_request_id: str, rfq_id: str, request_number: str, items: list[str], supplier_names: list[str]) -> dict:
    if not (settings.procurement_agent_gateway_url and settings.procurement_agent_gateway_token):
        raise DeliveryNotConfigured("NOVA agent gateway is not configured")
    url = settings.procurement_agent_gateway_url.rstrip("/") + "/api/rfq-team/start"
    try:
        with httpx.Client(timeout=80) as client:
            response = client.post(
                url,
                headers={"Authorization": "Bearer " + settings.procurement_agent_gateway_token},
                json={
                    "company_id": company_id,
                    "purchase_request_id": purchase_request_id,
                    "rfq_id": rfq_id,
                    "request_number": request_number,
                    "items": items,
                    "supplier_names": supplier_names,
                },
            )
            if response.is_error:
                raise DeliveryFailed("NOVA agent gateway returned HTTP {}".format(response.status_code))
            return response.json()
    except httpx.TimeoutException as exc:
        raise DeliveryFailed("NOVA agent gateway timed out") from exc
    except httpx.HTTPError as exc:
        raise DeliveryFailed("NOVA agent gateway is unavailable") from exc
