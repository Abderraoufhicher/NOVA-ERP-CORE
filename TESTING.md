
# NOVA Platform - Testing Guide

## 1. Install test dependencies

Run these commands from the repository root:

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
```

## 2. Run the standard test suite

```bash
python -m pytest -q
```

The test configuration forces an isolated SQLite database for the standard
test suite. It does not inherit the application's production DATABASE_URL.

PostgreSQL integration tests are skipped unless explicitly enabled.

## 3. Run PostgreSQL concurrency tests

Only use a dedicated, disposable PostgreSQL test database.

Never use the Render production database or any database containing real data.

Set all five environment variables before running the test:

```bash
NOVA_ENABLE_POSTGRES_TESTS=1
TEST_POSTGRES_URL=postgresql+psycopg://test_user:password@localhost:5432/nova_test
NOVA_TEST_POSTGRES_HOST=localhost
NOVA_TEST_POSTGRES_DB=nova_test
NOVA_TEST_POSTGRES_USER=test_user
```

The host, database name, and username must exactly match the values in
TEST_POSTGRES_URL.

The database name must contain the word `test`.

Then run:

```bash
python -m pytest -q tests/test_order_service.py -k postgres
```

Do not enable PostgreSQL integration tests unless the database is disposable
and dedicated to testing.

## 4. GitHub Actions

The workflow is located at:

`.github/workflows/tests.yml`

It runs automatically when changes are pushed to the `nova-repair` branch
and when pull requests target that branch.

It installs dependencies and runs:

```bash
python -m pytest -q
```

## 5. Login rate limiting

For a multi-worker production deployment, configure RATE_LIMIT_REDIS_URL
in the deployment environment.

Without Redis, the application uses an in-process rate limiter. This is
suitable only for development or a single worker.

Configured Redis failures fail closed.
