
# NOVA Database Inspection

This script inspects the PostgreSQL database without changing its schema or data.

## Requirements

- Python 3.11 or newer
- PostgreSQL database access
- A local `.env` file containing DATABASE_URL

## Windows PowerShell Setup

Run these commands from the project root:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell blocks activation, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## Environment Setup

Copy `.env.example` to `.env`.

Set DATABASE_URL to the PostgreSQL connection string.

Never commit `.env` or share its credentials.

## Run Inspection

```powershell
python scripts/inspect_database.py
```

The script reports:

- Database connection status
- Existing tables
- Columns and data types
- Foreign key relationships
- Alembic migration version, if initialized

## Safety

This inspection is read-only.

It does not create, alter, or delete tables.
It does not insert, update, or delete records.

Do not run Alembic upgrade commands until the database schema has been reviewed and a migration plan approved.
