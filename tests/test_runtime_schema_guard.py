"""Fail-closed schema checks for PostgreSQL production startup."""

from types import SimpleNamespace

import pytest

from app.db import assert_metadata_tables_exist


class _Inspector:
    def __init__(self, existing):
        self.existing = set(existing)

    def has_table(self, name, schema=None):
        return (schema + "." if schema else "") + name in self.existing or name in self.existing


class _PostgresEngine:
    class _Dialect:
        name = "postgresql"
    dialect = _Dialect()


def test_schema_guard_accepts_all_registered_tables():
    metadata = SimpleNamespace(sorted_tables=[
        SimpleNamespace(fullname="users", name="users", schema=None),
        SimpleNamespace(fullname="companies", name="companies", schema=None),
    ])
    assert_metadata_tables_exist(_PostgresEngine(), metadata, inspector_factory=lambda _: _Inspector({"users", "companies"}))


def test_schema_guard_rejects_missing_metadata_tables():
    metadata = SimpleNamespace(sorted_tables=[
        SimpleNamespace(fullname="users", name="users", schema=None),
        SimpleNamespace(fullname="company_biometric_device_tokens", name="company_biometric_device_tokens", schema=None),
    ])
    with pytest.raises(RuntimeError, match="company_biometric_device_tokens"):
        assert_metadata_tables_exist(_PostgresEngine(), metadata, inspector_factory=lambda _: _Inspector({"users"}))
