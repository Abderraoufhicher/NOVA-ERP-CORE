
import hashlib
import secrets

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuthActionToken


ALLOWED_PURPOSES = {
    "email_verification",
    "password_reset",
    "company_approval",
}


def hash_action_token(token: str) -> str:
    """Return the SHA-256 hash of an action token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_action_token(
    db: Session,
    user_id: int,
    purpose: str,
    expires_minutes: int,
) -> str:
    """
    Create a secure, single-use action token.

    Issuing a token invalidates every still-unused predecessor for the
    same user and purpose (password reset, email verification, and
    company approval alike), so only the most recently issued link works.
    Trade-off: a delayed older email's link stops working once a newer
    one is requested; the newest email is the one to use.

    Only the token hash is stored in the database.
    The caller must commit the transaction.
    """

    if purpose not in ALLOWED_PURPOSES:
        raise ValueError("Unsupported token purpose")

    if expires_minutes <= 0:
        raise ValueError("Token expiration must be positive")

    now = datetime.now(timezone.utc)

    previous_tokens = db.scalars(
        select(AuthActionToken)
        .where(
            AuthActionToken.user_id == user_id,
            AuthActionToken.purpose == purpose,
            AuthActionToken.used_at.is_(None),
        )
        .with_for_update()
    ).all()

    for previous_token in previous_tokens:
        previous_token.used_at = now

    raw_token = secrets.token_urlsafe(32)

    action_token = AuthActionToken(
        user_id=user_id,
        purpose=purpose,
        token_hash=hash_action_token(raw_token),
        expires_at=now + timedelta(minutes=expires_minutes),
    )

    db.add(action_token)
    db.flush()

    return raw_token


def consume_action_token(
    db: Session,
    raw_token: str,
    purpose: str,
) -> AuthActionToken | None:
    """
    Validate and consume a single-use action token.

    Locks the matching database row to prevent concurrent reuse.
    Returns None when invalid, expired, or already used.

    The caller must commit the transaction.
    """

    if purpose not in ALLOWED_PURPOSES:
        return None

    if not raw_token:
        return None

    token_hash = hash_action_token(raw_token)

    action_token = db.scalar(
        select(AuthActionToken)
        .where(
            AuthActionToken.token_hash == token_hash,
            AuthActionToken.purpose == purpose,
            AuthActionToken.used_at.is_(None),
        )
        .with_for_update()
    )

    if action_token is None:
        return None

    now = datetime.now(timezone.utc)
    expires_at = action_token.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at <= now:
        return None

    action_token.used_at = now
    db.flush()

    return action_token
