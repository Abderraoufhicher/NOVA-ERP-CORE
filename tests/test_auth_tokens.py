
from datetime import datetime, timedelta, timezone

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import AuthActionToken, User
from app.auth_tokens import (
    create_action_token,
    consume_action_token,
    hash_action_token,
)


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(bind=engine)

    with Session(engine) as session:
        yield session

    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def test_user(db):
    user = User(
        email="auth-test@example.com",
        email_verified=False,
        full_name="Authentication Test",
        hashed_password="test-password-hash",
        role="client",
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return user


def test_token_is_stored_as_hash(db, test_user):
    raw_token = create_action_token(
        db=db,
        user_id=test_user.id,
        purpose="email_verification",
        expires_minutes=30,
    )

    db.commit()

    stored_token = db.scalar(
        select(AuthActionToken).where(
            AuthActionToken.user_id == test_user.id
        )
    )

    assert stored_token is not None
    assert stored_token.token_hash == hash_action_token(raw_token)
    assert stored_token.token_hash != raw_token


def test_valid_token_can_only_be_used_once(db, test_user):
    raw_token = create_action_token(
        db=db,
        user_id=test_user.id,
        purpose="email_verification",
        expires_minutes=30,
    )

    db.commit()

    result = consume_action_token(
        db=db,
        raw_token=raw_token,
        purpose="email_verification",
    )

    assert result is not None
    assert result.user_id == test_user.id
    assert result.used_at is not None

    db.commit()

    assert consume_action_token(
        db=db,
        raw_token=raw_token,
        purpose="email_verification",
    ) is None


def test_expired_token_is_rejected(db, test_user):
    raw_token = create_action_token(
        db=db,
        user_id=test_user.id,
        purpose="password_reset",
        expires_minutes=30,
    )

    stored_token = db.scalar(
        select(AuthActionToken).where(
            AuthActionToken.token_hash == hash_action_token(raw_token)
        )
    )

    stored_token.expires_at = (
        datetime.now(timezone.utc) - timedelta(minutes=5)
    )

    db.commit()

    result = consume_action_token(
        db=db,
        raw_token=raw_token,
        purpose="password_reset",
    )

    assert result is None


def test_wrong_purpose_is_rejected(db, test_user):
    raw_token = create_action_token(
        db=db,
        user_id=test_user.id,
        purpose="email_verification",
        expires_minutes=30,
    )

    db.commit()

    result = consume_action_token(
        db=db,
        raw_token=raw_token,
        purpose="password_reset",
    )

    assert result is None


def test_new_verification_token_invalidates_previous_token(
    db,
    test_user,
):
    first_token = create_action_token(
        db=db,
        user_id=test_user.id,
        purpose="email_verification",
        expires_minutes=30,
    )

    db.commit()

    second_token = create_action_token(
        db=db,
        user_id=test_user.id,
        purpose="email_verification",
        expires_minutes=30,
    )

    db.commit()

    first_result = consume_action_token(
        db=db,
        raw_token=first_token,
        purpose="email_verification",
    )

    second_result = consume_action_token(
        db=db,
        raw_token=second_token,
        purpose="email_verification",
    )

    # Batch-5: only the newest token stays valid.
    assert first_result is None
    assert second_result is not None

    db.commit()

    assert consume_action_token(
        db=db,
        raw_token=first_token,
        purpose="email_verification",
    ) is None

    assert consume_action_token(
        db=db,
        raw_token=second_token,
        purpose="email_verification",
    ) is None


def test_invalid_purpose_cannot_create_token(db, test_user):
    with pytest.raises(ValueError):
        create_action_token(
            db=db,
            user_id=test_user.id,
            purpose="unsupported",
            expires_minutes=30,
        )


def test_non_positive_expiration_is_rejected(db, test_user):
    with pytest.raises(ValueError):
        create_action_token(
            db=db,
            user_id=test_user.id,
            purpose="email_verification",
            expires_minutes=0,
        )
