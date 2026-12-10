
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

import app.db as app_db


BASE_REVISION = "1a345cce3354"
EMAIL_AUTH_REVISION = "b7c2e91d4a60"


def test_email_auth_migration_preserves_existing_users(
    tmp_path,
    monkeypatch,
):
    database_path = tmp_path / "migration_test.db"
    database_url = f"sqlite:///{database_path}"

    # Ensure Alembic uses this isolated test database.
    monkeypatch.setattr(
        app_db,
        "database_url",
        database_url,
    )

    engine = create_engine(database_url)

    try:
        # Simulate the existing users table before email migration.
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    CREATE TABLE users (
                        id INTEGER PRIMARY KEY,
                        phone VARCHAR(40)
                    )
                    """
                )
            )

            connection.execute(
                text(
                    """
                    INSERT INTO users (id, phone)
                    VALUES (1, '+971500000000')
                    """
                )
            )

        config = Config("alembic.ini")

        # Mark the existing database as being at the known baseline.
        command.stamp(config, BASE_REVISION)

        # Apply only the email authentication migration.
        command.upgrade(config, EMAIL_AUTH_REVISION)

        inspector = inspect(engine)

        user_columns = {
            column["name"]
            for column in inspector.get_columns("users")
        }

        assert "email" in user_columns
        assert "email_verified" in user_columns
        assert "auth_action_tokens" in inspector.get_table_names()

        with engine.connect() as connection:
            user = connection.execute(
                text(
                    """
                    SELECT id, phone, email, email_verified
                    FROM users
                    WHERE id = 1
                    """
                )
            ).mappings().one()

            assert user["id"] == 1
            assert user["phone"] == "+971500000000"
            assert user["email"] is None
            assert user["email_verified"] in (False, 0)

            version = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()

            assert version == EMAIL_AUTH_REVISION

        indexes = inspector.get_indexes("auth_action_tokens")

        assert any(
            index["name"] == "ix_auth_action_tokens_token_hash"
            and index["unique"]
            for index in indexes
        )

    finally:
        engine.dispose()
