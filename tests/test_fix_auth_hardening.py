"""Batch-5 auth hardening: TOTP key separation, backup codes, token
predecessor invalidation, CORS env override."""
import base64
import hashlib
import re

import pyotp
import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import auth_2fa
from app.auth_tokens import consume_action_token, create_action_token
from app.config import settings
from app.db import Base
from app.models import User, UserSecurity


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
def user(db):
    row = User(
        email="hardening@example.com",
        email_verified=True,
        full_name="Hardening Test",
        hashed_password="x",
        role="client",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _legacy_encrypt(value: str) -> str:
    key = base64.urlsafe_b64encode(
        hashlib.sha256(settings.secret_key.encode()).digest()
    )
    return Fernet(key).encrypt(value.encode()).decode()


# --- TOTP key separation ---------------------------------------------------

def test_totp_encrypt_roundtrip_and_not_legacy_key(monkeypatch):
    monkeypatch.delenv("TOTP_ENCRYPTION_SECRET", raising=False)
    secret = pyotp.random_base32()
    ciphertext = auth_2fa._encrypt(secret)
    assert auth_2fa._decrypt(ciphertext) == secret
    # New ciphertext must not be readable with the old shared-secret key.
    legacy_key = base64.urlsafe_b64encode(
        hashlib.sha256(settings.secret_key.encode()).digest()
    )
    with pytest.raises(InvalidToken):
        Fernet(legacy_key).decrypt(ciphertext.encode())


def test_legacy_encrypted_secret_still_decrypts(monkeypatch):
    monkeypatch.delenv("TOTP_ENCRYPTION_SECRET", raising=False)
    secret = pyotp.random_base32()
    plain, was_legacy = auth_2fa._decrypt_with_flag(_legacy_encrypt(secret))
    assert plain == secret
    assert was_legacy is True


def test_dedicated_totp_secret_env(monkeypatch):
    monkeypatch.setenv("TOTP_ENCRYPTION_SECRET", "dedicated-test-secret-0123456789abcdef")
    secret = pyotp.random_base32()
    ciphertext = auth_2fa._encrypt(secret)
    assert auth_2fa._decrypt(ciphertext) == secret
    # Pre-dedicated-secret ciphertexts (HKDF from SECRET_KEY, and legacy)
    # still decrypt and are flagged for re-encryption.
    monkeypatch.delenv("TOTP_ENCRYPTION_SECRET")
    hkdf_ciphertext = auth_2fa._encrypt(secret)
    monkeypatch.setenv("TOTP_ENCRYPTION_SECRET", "dedicated-test-secret-0123456789abcdef")
    plain, was_legacy = auth_2fa._decrypt_with_flag(hkdf_ciphertext)
    assert (plain, was_legacy) == (secret, True)
    plain, was_legacy = auth_2fa._decrypt_with_flag(_legacy_encrypt(secret))
    assert (plain, was_legacy) == (secret, True)


def _enroll_legacy(db, user, monkeypatch):
    monkeypatch.delenv("TOTP_ENCRYPTION_SECRET", raising=False)
    secret = pyotp.random_base32()
    codes = auth_2fa._new_backup_codes()
    row = UserSecurity(
        user_id=user.id,
        totp_enabled=True,
        totp_secret_enc=_legacy_encrypt(secret),
        backup_code_hashes=[auth_2fa._backup_code_hash(c) for c in codes],
    )
    db.add(row)
    db.commit()
    return secret, codes


def test_verify_login_with_legacy_secret_reencrypts(db, user, monkeypatch):
    secret, _codes = _enroll_legacy(db, user, monkeypatch)
    challenge = auth_2fa.issue_login_challenge(db, user)
    result = auth_2fa.verify_login(
        auth_2fa.CodeInput(code=pyotp.TOTP(secret).now()),
        authorization=f"Bearer {challenge['challenge_token']}",
        db=db,
    )
    assert result["access_token"]
    row = db.get(UserSecurity, user.id)
    # Stored ciphertext migrated off the legacy key.
    plain, was_legacy = auth_2fa._decrypt_with_flag(row.totp_secret_enc)
    assert plain == secret
    assert was_legacy is False


# --- Backup codes ----------------------------------------------------------

def test_backup_code_format_and_entropy():
    codes = auth_2fa._new_backup_codes()
    assert len(codes) == 10
    assert len(set(codes)) == 10
    pattern = re.compile(r"^[ABCDEFGHJKMNPQRSTVWXYZ23456789]{4}(-[ABCDEFGHJKMNPQRSTVWXYZ23456789]{4}){3}$")
    for code in codes:
        assert pattern.match(code), code
    # 16 chars over a 31-symbol alphabet ~= 79 bits (was 40-bit hex).


def test_backup_code_hash_normalization_and_legacy_compat():
    code = auth_2fa._new_backup_codes(1)[0]
    assert auth_2fa._backup_code_hash(code) == auth_2fa._backup_code_hash(
        code.replace("-", "").lower()
    )
    # Legacy 10-hex-char codes were hashed as sha256(uppercase code).
    legacy = "A1B2C3D4E5"
    assert auth_2fa._backup_code_hash(legacy) == hashlib.sha256(
        legacy.encode()
    ).hexdigest()


def test_backup_code_single_use_via_verify_login(db, user, monkeypatch):
    _secret, codes = _enroll_legacy(db, user, monkeypatch)
    challenge = auth_2fa.issue_login_challenge(db, user)
    result = auth_2fa.verify_login(
        auth_2fa.CodeInput(code=codes[0].lower()),
        authorization=f"Bearer {challenge['challenge_token']}",
        db=db,
    )
    assert result["access_token"]
    row = db.get(UserSecurity, user.id)
    assert len(row.backup_code_hashes) == 9

    challenge = auth_2fa.issue_login_challenge(db, user)
    with pytest.raises(HTTPException) as error:
        auth_2fa.verify_login(
            auth_2fa.CodeInput(code=codes[0]),
            authorization=f"Bearer {challenge['challenge_token']}",
            db=db,
        )
    assert error.value.status_code == 401


# --- Action-token predecessor invalidation ---------------------------------

@pytest.mark.parametrize(
    "purpose", ["password_reset", "email_verification", "company_approval"]
)
def test_new_token_invalidates_predecessors(db, user, purpose):
    first = create_action_token(db, user.id, purpose, 30)
    db.commit()
    second = create_action_token(db, user.id, purpose, 30)
    db.commit()
    assert consume_action_token(db, first, purpose) is None
    assert consume_action_token(db, second, purpose) is not None
    db.commit()
    # Single-use still holds for the surviving token.
    assert consume_action_token(db, second, purpose) is None


def test_token_invalidation_scoped_to_purpose(db, user):
    verification = create_action_token(db, user.id, "email_verification", 30)
    db.commit()
    create_action_token(db, user.id, "password_reset", 30)
    db.commit()
    assert consume_action_token(db, verification, "email_verification") is not None


# --- CORS env parsing -------------------------------------------------------

def test_cors_env_override_and_defaults(monkeypatch):
    from app.main import _cors_allowed_origins

    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    assert _cors_allowed_origins() == settings.allowed_origins

    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        "https://app.example.com/, https://admin.example.com,https://app.example.com",
    )
    assert _cors_allowed_origins() == [
        "https://app.example.com",
        "https://admin.example.com",
    ]

    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "  ")
    assert _cors_allowed_origins() == settings.allowed_origins
