
"""Read-only database inspection for NOVA migration preparation."""

import os
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError


def main() -> None:
    # Load environment variables from the project .env file.
    load_dotenv()

    database_url = os.environ.get("DATABASE_URL")

    if not database_url:
        print("ERROR: DATABASE_URL is not configured.")
        sys.exit(1)

    safe_url = make_url(database_url)
    print("DATABASE IDENTITY")
    print("=================")
    print("Host:", safe_url.host or "NOT AVAILABLE")
    print("Port:", safe_url.port or "DEFAULT")
    print("Database:", safe_url.database or "NOT AVAILABLE")
    print("Credentials: NOT DISPLAYED")
    print("Connection string: NOT DISPLAYED")

    try:
        engine = create_engine(
            database_url,
            pool_pre_ping=True,
            hide_parameters=True,
            echo=False,
        )
    except Exception:
        print("ERROR: Could not create database engine. Check DATABASE_URL.")
        sys.exit(1)

    try:
        with engine.connect() as connection:
            inspector = inspect(connection)
            tables = sorted(inspector.get_table_names())

            print("NOVA DATABASE INSPECTION")
            print("========================")
            print("Database connection: OK")
            print(f"Tables found: {len(tables)}")

            for table_name in tables:
                if table_name == "alembic_version":
                    continue

                print(f"\nTABLE: {table_name}")

                for column in inspector.get_columns(table_name):
                    print(
                        f"  COLUMN: {column['name']} | "
                        f"TYPE: {column['type']} | "
                        f"NULLABLE: {column['nullable']}"
                    )

                for fk in inspector.get_foreign_keys(table_name):
                    print(
                        f"  FOREIGN KEY: {fk['constrained_columns']} "
                        f"-> {fk['referred_table']}."
                        f"{fk['referred_columns']}"
                    )

            if "alembic_version" in tables:
                versions = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).fetchall()

                print("\nALEMBIC VERSION:")
                for row in versions:
                    print(f"  {row[0]}")
            else:
                print("\nALEMBIC VERSION: Not initialized")

            print("\nINSPECTION COMPLETE - NO DATABASE CHANGES MADE.")

    except SQLAlchemyError:
        print(
            "ERROR: Database inspection failed. "
            "Check DATABASE_URL, database availability, and permissions."
        )
        sys.exit(1)

    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
