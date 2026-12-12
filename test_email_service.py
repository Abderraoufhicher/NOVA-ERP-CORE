
import io
import json
import urllib.error

import pytest

from app import email_service
from app.config import settings


class FakeResponse:
    status = 201

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def configure_email(monkeypatch):
    monkeypatch.setattr(
        settings,
        "brevo_api_key",
        "test-brevo-api-key",
    )
    monkeypatch.setattr(
        settings,
        "smtp_from_email",
        "verified@example.com",
    )


def test_send_email_builds_valid_brevo_request(monkeypatch):
    configure_email(monkeypatch)

    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(
        email_service.urllib.request,
        "urlopen",
        fake_urlopen,
    )

    email_service.send_email(
        recipient="customer@example.com",
        subject="NOVA verification",
        text_body="Verify your account",
        html_body="<p>Verify your account</p>",
    )

    request = captured["request"]

    assert request.full_url == email_service.BREVO_EMAIL_API_URL
    assert request.get_method() == "POST"
    assert request.get_header("Api-key") == "test-brevo-api-key"

    payload = json.loads(request.data.decode("utf-8"))

    assert payload["sender"]["email"] == "verified@example.com"
    assert payload["to"][0]["email"] == "customer@example.com"
    assert payload["subject"] == "NOVA verification"
    assert payload["textContent"] == "Verify your account"
    assert payload["htmlContent"] == "<p>Verify your account</p>"

    assert captured["timeout"] == settings.smtp_timeout_seconds


def test_send_email_fails_when_api_key_is_missing(monkeypatch):
    monkeypatch.setattr(settings, "brevo_api_key", None)
    monkeypatch.setattr(
        settings,
        "smtp_from_email",
        "verified@example.com",
    )

    with pytest.raises(RuntimeError, match="BREVO_API_KEY"):
        email_service.send_email(
            recipient="customer@example.com",
            subject="Test",
            text_body="Test",
        )


def test_send_email_fails_when_sender_is_missing(monkeypatch):
    monkeypatch.setattr(
        settings,
        "brevo_api_key",
        "test-brevo-api-key",
    )
    monkeypatch.setattr(settings, "smtp_from_email", None)

    with pytest.raises(RuntimeError, match="SMTP_FROM_EMAIL"):
        email_service.send_email(
            recipient="customer@example.com",
            subject="Test",
            text_body="Test",
        )


def test_send_email_handles_brevo_http_error(monkeypatch):
    configure_email(monkeypatch)

    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(
            url=email_service.BREVO_EMAIL_API_URL,
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b'{"message":"Invalid API key"}'),
        )

    monkeypatch.setattr(
        email_service.urllib.request,
        "urlopen",
        fake_urlopen,
    )

    with pytest.raises(RuntimeError, match="HTTP 401"):
        email_service.send_email(
            recipient="customer@example.com",
            subject="Test",
            text_body="Test",
        )


def test_send_email_handles_connection_error(monkeypatch):
    configure_email(monkeypatch)

    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("Connection timed out")

    monkeypatch.setattr(
        email_service.urllib.request,
        "urlopen",
        fake_urlopen,
    )

    with pytest.raises(RuntimeError, match="Could not connect"):
        email_service.send_email(
            recipient="customer@example.com",
            subject="Test",
            text_body="Test",
        )
