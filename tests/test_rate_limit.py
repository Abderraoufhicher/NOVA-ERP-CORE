from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from app import security


class RedisStub:
    def __init__(self):
        self.calls = []
        self.deleted = []
        self.allow = 1

    def eval(self, *args):
        self.calls.append(args)
        return self.allow

    def delete(self, *keys):
        self.deleted.extend(keys)


def test_rate_limit_with_redis_uses_one_atomic_shared_script(monkeypatch):
    client = RedisStub()
    monkeypatch.setattr(security.settings, "rate_limit_redis_url", "redis://example/0")
    monkeypatch.setattr(security, "_get_redis_client", lambda: client)
    security.check_login_rate_limit(["phone:+111", "ip:127.0.0.1"])
    assert len(client.calls) == 1
    assert "ZREMRANGEBYSCORE" in client.calls[0][0]
    assert len(client.calls[0][1:3]) == 2


def test_rate_limit_redis_denial_returns_429(monkeypatch):
    client = RedisStub()
    client.allow = 0
    monkeypatch.setattr(security.settings, "rate_limit_redis_url", "redis://example/0")
    monkeypatch.setattr(security, "_get_redis_client", lambda: client)
    with pytest.raises(HTTPException) as error:
        security.check_login_rate_limit(["phone:+111"])
    assert error.value.status_code == 429


def test_rate_limit_configured_redis_failure_fails_closed(monkeypatch):
    class BrokenRedis:
        def eval(self, *args):
            raise ConnectionError("unavailable")
    monkeypatch.setattr(security.settings, "rate_limit_redis_url", "redis://example/0")
    monkeypatch.setattr(security, "_get_redis_client", lambda: BrokenRedis())
    with pytest.raises(HTTPException) as error:
        security.check_login_rate_limit(["ip:127.0.0.1"])
    assert error.value.status_code == 503


def test_successful_login_clears_redis_phone_key(monkeypatch):
    client = RedisStub()
    monkeypatch.setattr(security.settings, "rate_limit_redis_url", "redis://example/0")
    monkeypatch.setattr(security, "_get_redis_client", lambda: client)
    security.clear_login_failures("phone:+111")
    assert client.deleted and client.deleted[0].startswith("nova:login:")
