"""Static-hosting CORS: Pages production + exact preview subdomains only."""
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def _preflight(origin):
    return client.options("/health", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET"})

def test_pages_production_and_preview_allowed():
    for origin in ("https://nova-erp-core.pages.dev",
                   "https://fix-preview.nova-erp-core.pages.dev"):
        r = _preflight(origin)
        assert r.headers.get("access-control-allow-origin") == origin

def test_foreign_and_lookalike_origins_denied():
    for origin in ("https://evil.example.com",
                   "https://nova-erp-core.pages.dev.evil.com",
                   "https://other-project.pages.dev"):
        r = _preflight(origin)
        assert r.headers.get("access-control-allow-origin") != origin
