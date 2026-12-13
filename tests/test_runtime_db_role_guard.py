"""Startup guard for PostgreSQL roles that can bypass tenant RLS."""

from contextlib import contextmanager

import pytest

from app.db import assert_runtime_role_is_not_privileged


class _Result:
    def __init__(self, row):
        self._row = row

    def one_or_none(self):
        return self._row


class _Connection:
    def __init__(self, row):
        self.row = row

    def execute(self, _query):
        return _Result(self.row)


class _Engine:
    class _Dialect:
        name = "postgresql"

    dialect = _Dialect()

    def __init__(self, row):
        self.row = row

    @contextmanager
    def connect(self):
        yield _Connection(self.row)


def test_runtime_role_guard_allows_least_privilege_postgres_role():
    assert_runtime_role_is_not_privileged(_Engine(("nova_runtime", False, False)))


@pytest.mark.parametrize(
    "row",
    [
        ("postgres", True, True),
        ("nova_runtime", False, True),
        ("unknown", False, False),
    ],
)
def test_runtime_role_guard_rejects_unverifiable_or_privileged_role(row):
    with pytest.raises(RuntimeError):
        assert_runtime_role_is_not_privileged(_Engine(row))


def test_runtime_role_guard_is_noop_for_non_postgres_backends():
    class SQLiteEngine:
        class _Dialect:
            name = "sqlite"

        dialect = _Dialect()

    assert_runtime_role_is_not_privileged(SQLiteEngine())
