from fastapi import FastAPI, Query
from fastapi.testclient import TestClient

import app.main as main


def make_client(monkeypatch):
    monkeypatch.setattr(main, "_get_redis_client", lambda: None)
    main._request_buckets.clear()

    application = FastAPI()
    application.middleware("http")(main.rate_limit_and_paginate)

    @application.get("/procurement/inventory/valuation/{item_id}/transactions")
    def list_inventory_transactions(
        item_id: str,
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ):
        rows = list(range(20))
        return rows[offset:offset + limit]

    @application.get("/procurement/recent")
    def list_recent_events(limit: int = Query(100, ge=1, le=250)):
        return list(range(limit))

    @application.get("/procurement/unpaginated")
    def list_unpaginated_events():
        return list(range(75))

    return application


def test_explicit_limit_offset_route_is_not_paginated_twice(monkeypatch):
    with TestClient(make_client(monkeypatch)) as client:
        response = client.get(
            "/procurement/inventory/valuation/item-1/transactions"
            "?limit=3&offset=2"
        )

    assert response.status_code == 200
    assert response.json() == [2, 3, 4]
    assert "x-total-count" not in response.headers


def test_route_level_limit_is_not_silently_reduced_to_global_default(monkeypatch):
    with TestClient(make_client(monkeypatch)) as client:
        response = client.get("/procurement/recent?limit=100")

    assert response.status_code == 200
    assert response.json() == list(range(100))
    assert "x-total-count" not in response.headers


def test_global_pagination_remains_for_routes_without_pagination_params(monkeypatch):
    with TestClient(make_client(monkeypatch)) as client:
        response = client.get("/procurement/unpaginated?limit=10&offset=20")

    assert response.status_code == 200
    assert response.json() == list(range(20, 30))
    assert response.headers["x-total-count"] == "75"
    assert 'rel="next"' in response.headers.get("link", "")
