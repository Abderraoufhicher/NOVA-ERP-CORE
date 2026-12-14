import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, Header, HTTPException
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import User, UserSecurity
from app.security import (JWT_ALGORITHM, check_login_attempts, clear_login_failures,
                          create_access_token, get_current_user, record_login_failure, verify_password)

router = APIRouter(prefix="/auth/2fa", tags=["Two-factor authentication"])


def _fernet():
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.secret_key.encode()).digest())
    return Fernet(key)


def _encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def _decrypt(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        raise HTTPException(500, "Stored authenticator secret cannot be decrypted")


def _security_row(db: Session, user_id: int) -> UserSecurity:
    row = db.get(UserSecurity, user_id)
    if row is None:
        row = UserSecurity(user_id=user_id, backup_code_hashes=[])
        db.add(row)
        db.flush()
    return row


def mfa_required_for_user(db: Session, user: User) -> bool:
    """MFA is opt-in for every account, regardless of platform or company role.

    Keep this helper for the status API and callers that need to expose policy,
    but never infer a mandatory MFA requirement from privileged roles.
    """
    return False


def issue_login_challenge(db: Session, user: User) -> dict:
    row = _security_row(db, user.id)
    if not row.totp_enabled:
        return {"access_token": create_access_token(str(user.id), auth_version=user.auth_version), "token_type": "bearer"}
    jti = secrets.token_hex(24)
    row.last_challenge_jti = jti
    db.commit()
    now = datetime.now(timezone.utc)
    token = jwt.encode({
        "sub": str(user.id), "iat": now, "exp": now + timedelta(minutes=5),
        "type": "mfa_enroll" if not row.totp_enabled else "mfa_challenge", "ver": user.auth_version, "jti": jti,
    }, settings.secret_key, algorithm=JWT_ALGORITHM)
    return {"mfa_required": True, "enrollment_required": not row.totp_enabled,
            "challenge_token": token, "token_type": "mfa_challenge"}


def _challenge_user(authorization: str | None, db: Session, expected: set[str]):
    raw = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
    try:
        payload = jwt.decode(raw, settings.secret_key, algorithms=[JWT_ALGORITHM])
        if payload.get("type") not in expected or not str(payload.get("sub", "")).isdecimal():
            raise ValueError("wrong challenge type")
        user = db.get(User, int(payload["sub"]))
        # Serialize challenge consumption: concurrent requests using the same
        # challenge must not both pass the single-use JTI check.
        row = db.scalar(
            select(UserSecurity)
            .where(UserSecurity.user_id == user.id)
            .with_for_update()
        ) if user else None
        if (user is None or row is None or payload.get("ver", 0) != user.auth_version
                or not payload.get("jti") or row.last_challenge_jti != payload.get("jti")):
            raise ValueError("challenge already used")
        return user, row
    except (JWTError, ValueError, TypeError, KeyError):
        raise HTTPException(401, "Invalid or expired two-factor challenge")


class CodeInput(BaseModel):
    code: str = Field(min_length=6, max_length=20)


@router.get("/status")
def status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(UserSecurity, user.id)
    return {"enabled": bool(row and row.totp_enabled), "required": mfa_required_for_user(db, user),
            "backup_codes_remaining": len(row.backup_code_hashes) if row else 0}


class MfaDisableInput(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=20)


@router.post("/disable")
def disable_mfa(
    data: MfaDisableInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Allow a user to turn off opt-in MFA only after rate-limited fresh verification."""
    rate_key = f"mfa-disable:{user.id}"
    # Apply the same failure window to password and factor verification. Checking
    # the password before the limiter previously allowed unthrottled guessing.
    check_login_attempts([rate_key])
    if not verify_password(data.password, user.hashed_password):
        record_login_failure([rate_key])
        raise HTTPException(401, "Password confirmation failed")

    row = db.scalar(
        select(UserSecurity)
        .where(UserSecurity.user_id == user.id)
        .with_for_update()
    )
    if row is None or not row.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is not enabled")

    code = data.code.strip().replace(" ", "")
    backup_hash = hashlib.sha256(code.upper().encode()).hexdigest()
    if backup_hash in (row.backup_code_hashes or []):
        row.backup_code_hashes = [x for x in row.backup_code_hashes if x != backup_hash]
    else:
        secret = _decrypt(row.totp_secret_enc)
        now_step = int(datetime.now(timezone.utc).timestamp() // 30)
        matched = next(
            (step for step in range(now_step - 1, now_step + 2)
             if step > row.last_totp_counter and secret
             and pyotp.TOTP(secret).verify(code, for_time=step * 30)),
            None,
        )
        if matched is None:
            record_login_failure([rate_key])
            raise HTTPException(401, "Invalid or already-used authenticator or recovery code")
        row.last_totp_counter = matched

    clear_login_failures(rate_key)
    row.totp_enabled = False
    row.totp_secret_enc = None
    row.pending_secret_enc = None
    row.backup_code_hashes = []
    row.last_totp_counter = 0
    row.last_challenge_jti = None
    db.commit()
    return {"enabled": False, "required": False, "message": "Two-factor authentication disabled"}


class SelfSetupInput(BaseModel):
    password: str = Field(min_length=1, max_length=128)



class BackupCodeRegenerationInput(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=20)


@router.post("/backup-codes/regenerate")
def regenerate_backup_codes(
    data: BackupCodeRegenerationInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rate_key = f"mfa-backup-regenerate:{user.id}"
    check_login_attempts([rate_key])
    if not verify_password(data.password, user.hashed_password):
        record_login_failure([rate_key])
        raise HTTPException(401, "Password confirmation failed")

    row = db.scalar(
        select(UserSecurity)
        .where(UserSecurity.user_id == user.id)
        .with_for_update()
    )
    if row is None or not row.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is not enabled")

    secret = _decrypt(row.totp_secret_enc)
    code = data.code.strip().replace(" ", "")
    now_step = int(datetime.now(timezone.utc).timestamp() // 30)
    matched = next(
        (step for step in range(now_step - 1, now_step + 2)
         if step > row.last_totp_counter and secret and pyotp.TOTP(secret).verify(code, for_time=step * 30)),
        None,
    )
    if matched is None:
        record_login_failure([rate_key])
        raise HTTPException(401, "Invalid or already-used authenticator code")

    clear_login_failures(rate_key)
    codes = [secrets.token_hex(5).upper() for _ in range(10)]
    row.backup_code_hashes = [hashlib.sha256(item.encode()).hexdigest() for item in codes]
    row.last_totp_counter = matched
    db.commit()
    return {"backup_codes": codes, "backup_codes_remaining": len(codes)}


@router.post("/self-setup")
def self_setup(data: SelfSetupInput, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Require fresh proof of the account password before changing a security factor.
    # Rate-limit password confirmation failures just like other MFA mutations.
    rate_key = f"mfa-self-setup:{user.id}"
    check_login_attempts([rate_key])
    if not verify_password(data.password, user.hashed_password):
        record_login_failure([rate_key])
        raise HTTPException(401, "Password confirmation failed")
    clear_login_failures(rate_key)
    row = _security_row(db, user.id)
    if row.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is already enabled")
    secret = pyotp.random_base32()
    row.pending_secret_enc = _encrypt(secret)
    db.commit()
    return {"secret": secret, "otpauth_uri": pyotp.TOTP(secret).provisioning_uri(
        name=user.email or str(user.id), issuer_name="NOVA Platform")}


@router.post("/self-setup/verify")
def verify_self_setup(data: CodeInput, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _security_row(db, user.id)
    if row.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is already enabled")
    rate_key = f"mfa-self-setup:{user.id}"
    check_login_attempts([rate_key])
    secret = _decrypt(row.pending_secret_enc)
    if not secret or not pyotp.TOTP(secret).verify(data.code.strip(), valid_window=1):
        record_login_failure([rate_key])
        raise HTTPException(400, "Invalid authenticator code")
    clear_login_failures(rate_key)
    codes = [secrets.token_hex(5).upper() for _ in range(10)]
    row.totp_secret_enc = _encrypt(secret)
    row.pending_secret_enc = None
    row.totp_enabled = True
    row.backup_code_hashes = [hashlib.sha256(code.encode()).hexdigest() for code in codes]
    row.last_totp_counter = int(datetime.now(timezone.utc).timestamp() // 30)
    db.commit()
    return {"access_token": create_access_token(str(user.id), mfa_verified=True, auth_version=user.auth_version),
            "token_type": "bearer", "backup_codes": codes}


@router.post("/setup")
def setup(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    user, row = _challenge_user(authorization, db, {"mfa_enroll"})
    secret = pyotp.random_base32()
    row.pending_secret_enc = _encrypt(secret)
    db.commit()
    return {"secret": secret, "otpauth_uri": pyotp.TOTP(secret).provisioning_uri(
        name=user.email or str(user.id), issuer_name="NOVA Platform")}


@router.post("/setup/verify")
def verify_setup(data: CodeInput, authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    user, row = _challenge_user(authorization, db, {"mfa_enroll"})
    rate_key = f"mfa-setup:{user.id}"
    check_login_attempts([rate_key])
    secret = _decrypt(row.pending_secret_enc)
    if not secret or not pyotp.TOTP(secret).verify(data.code.strip(), valid_window=1):
        record_login_failure([rate_key])
        raise HTTPException(400, "Invalid authenticator code")
    clear_login_failures(rate_key)
    codes = [secrets.token_hex(5).upper() for _ in range(10)]
    row.totp_secret_enc = _encrypt(secret)
    row.pending_secret_enc = None
    row.totp_enabled = True
    row.backup_code_hashes = [hashlib.sha256(c.encode()).hexdigest() for c in codes]
    row.last_challenge_jti = None
    row.last_totp_counter = int(datetime.now(timezone.utc).timestamp() // 30)
    db.commit()
    return {"access_token": create_access_token(str(user.id), mfa_verified=True, auth_version=user.auth_version),
            "token_type": "bearer", "backup_codes": codes}


@router.post("/verify-login")
def verify_login(data: CodeInput, authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    user, row = _challenge_user(authorization, db, {"mfa_challenge"})
    rate_key = f"mfa-login:{user.id}"
    check_login_attempts([rate_key])
    secret = _decrypt(row.totp_secret_enc)
    code = data.code.strip().replace(" ", "")
    backup_hash = hashlib.sha256(code.upper().encode()).hexdigest()
    if backup_hash in (row.backup_code_hashes or []):
        row.backup_code_hashes = [x for x in row.backup_code_hashes if x != backup_hash]
    else:
        if not secret or not code.isdigit():
            record_login_failure([rate_key])
            raise HTTPException(401, "Invalid authenticator or recovery code")
        totp = pyotp.TOTP(secret)
        now_step = int(datetime.now(timezone.utc).timestamp() // 30)
        matched = next((step for step in range(now_step - 1, now_step + 2)
                        if step > row.last_totp_counter and totp.verify(code, for_time=step * 30)), None)
        if matched is None:
            record_login_failure([rate_key])
            raise HTTPException(401, "Invalid or already-used authenticator code")
        row.last_totp_counter = matched
    clear_login_failures(rate_key)
    row.last_challenge_jti = None
    db.commit()
    return {"access_token": create_access_token(str(user.id), mfa_verified=True, auth_version=user.auth_version), "token_type": "bearer"}
