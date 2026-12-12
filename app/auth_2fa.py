import base64
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, Depends, Header, HTTPException
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db, platform_access_context
from app.models import User, UserSecurity
from app.security import (JWT_ALGORITHM, check_login_attempts, clear_login_failures,
                          create_access_token, get_current_user, record_login_failure, verify_password)

router = APIRouter(prefix="/auth/2fa", tags=["Two-factor authentication"])


# ---------------------------------------------------------------------------
# TOTP secret encryption key separation.
#
# JWTs (access tokens in app/security.py, MFA challenge tokens below) are
# signed directly with settings.secret_key; that is intentionally unchanged
# so existing sessions/challenges stay valid. TOTP secrets at rest are
# encrypted with a *separate* Fernet key derived via HKDF-SHA256 with a
# distinct info label, so the encryption key is never the JWT signing key
# and neither can be substituted for the other.
#
# True independence is available by setting TOTP_ENCRYPTION_SECRET (a
# dedicated random secret, >=32 chars) in the environment: the HKDF input
# then comes from it instead of SECRET_KEY, so leaking one secret does not
# compromise the other. (Parent: consider promoting this to app/config.py.)
#
# Compatibility: ciphertexts written before this change used
# Fernet(base64(sha256(SECRET_KEY))). _decrypt_with_flag tries, in order,
# the current key, the HKDF-from-SECRET_KEY key (covers ciphertexts written
# before TOTP_ENCRYPTION_SECRET was set), and the legacy key. Callers that
# successfully verify a code re-encrypt under the current key, so stored
# secrets migrate opportunistically with no enrollment breakage.
# ---------------------------------------------------------------------------

_TOTP_HKDF_INFO = b"nova-erp:totp-secret-encryption:v2"
_TOTP_HKDF_SALT = b"nova-erp"


def _hkdf_fernet(master_secret: str) -> Fernet:
    derived = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_TOTP_HKDF_SALT,
        info=_TOTP_HKDF_INFO,
    ).derive(master_secret.encode())
    return Fernet(base64.urlsafe_b64encode(derived))


def _legacy_fernet() -> Fernet:
    """Pre-separation key: Fernet(base64(sha256(SECRET_KEY))). Decrypt-only."""
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.secret_key.encode()).digest())
    return Fernet(key)


def _fernet() -> Fernet:
    """Current TOTP encryption key (never the raw JWT signing key)."""
    dedicated = os.getenv("TOTP_ENCRYPTION_SECRET", "").strip()
    return _hkdf_fernet(dedicated or settings.secret_key)


def _encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def _decrypt_with_flag(value: str | None) -> tuple[str | None, bool]:
    """Decrypt; second element True when a non-current (legacy) key matched,
    meaning the caller should re-encrypt under the current key."""
    if not value:
        return None, False
    candidates = [_fernet()]
    if os.getenv("TOTP_ENCRYPTION_SECRET", "").strip():
        # Ciphertexts written before the dedicated secret was configured.
        candidates.append(_hkdf_fernet(settings.secret_key))
    candidates.append(_legacy_fernet())
    for index, fernet in enumerate(candidates):
        try:
            return fernet.decrypt(value.encode()).decode(), index > 0
        except (InvalidToken, ValueError):
            continue
    raise HTTPException(500, "Stored authenticator secret cannot be decrypted")


def _decrypt(value: str | None) -> str | None:
    return _decrypt_with_flag(value)[0]


def _reencrypt_if_legacy(row: UserSecurity, secret: str | None, was_legacy: bool) -> None:
    if was_legacy and secret and row.totp_secret_enc:
        row.totp_secret_enc = _encrypt(secret)


# Backup/recovery codes: 16 chars from a 32-symbol unambiguous alphabet
# (no 0/O/1/I/L/U) = ~79 bits of entropy, grouped XXXX-XXXX-XXXX-XXXX for
# transcription. Only SHA-256 hashes of the normalized code are stored.
# Legacy 10-hex-char (40-bit) codes keep working until regenerated because
# normalization (strip spaces/hyphens, uppercase) leaves them unchanged.
_BACKUP_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"  # 31 symbols, unambiguous
_BACKUP_CODE_LENGTH = 16


def _new_backup_codes(count: int = 10) -> list[str]:
    codes = []
    for _ in range(count):
        raw = "".join(secrets.choice(_BACKUP_CODE_ALPHABET) for _ in range(_BACKUP_CODE_LENGTH))
        codes.append("-".join(raw[i:i + 4] for i in range(0, _BACKUP_CODE_LENGTH, 4)))
    return codes


def _backup_code_hash(code: str) -> str:
    normalized = code.strip().replace(" ", "").replace("-", "").upper()
    return hashlib.sha256(normalized.encode()).hexdigest()


def _security_row(db: Session, user_id: int) -> UserSecurity:
    row = db.get(UserSecurity, user_id)
    if row is None:
        row = UserSecurity(user_id=user_id, backup_code_hashes=[])
        db.add(row)
        db.flush()
    return row


#: Company roles whose holders must use TOTP MFA (when the policy setting is
#: on). These roles can move money, see payroll/HR data, or administer a
#: tenant, so a phished password alone must not be enough to sign in.
PRIVILEGED_COMPANY_ROLES = frozenset({
    "company_admin",
    "company_admin_limited",
    "hr_manager",
    "accounts_manager",
    # Enterprise roles with company-wide read/approve reach; the
    # read-only auditor/board see everything, so they are privileged
    # for MFA purposes even though they cannot write.
    "general_manager",
    "finance_manager",
    "board_member",
    "internal_auditor",
})


def mfa_required_for_user(db: Session, user: User) -> bool:
    """Whether policy mandates TOTP MFA for this account.

    True (when ``require_mfa_for_privileged_roles`` is on) for the platform
    owner, holders of an active delegated platform-admin grant, and users
    with an active company membership in a privileged role. The ``service``
    principal is exempt: it authenticates with its own scoped credentials
    and cannot perform an interactive TOTP flow.
    """
    if not settings.require_mfa_for_privileged_roles:
        return False
    if user.role == "service":
        return False
    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    if owner_email and (user.email or "").strip().lower() == owner_email:
        return True
    # Imported here to avoid import cycles at module load.
    from app.platform_admin_models import PlatformAdminGrant
    from app.procurement.models import CompanyMembership

    if db.scalar(
        select(PlatformAdminGrant.id).where(
            PlatformAdminGrant.user_id == user.id,
            PlatformAdminGrant.is_active.is_(True),
        )
    ) is not None:
        return True
    # Caller has already verified the user's credentials/session; the
    # query is scoped to this user only, across their companies. Without
    # it, a privileged role in another company would be invisible under
    # a single-company context and MFA could be bypassed.
    with platform_access_context(
        db, justification="mfa_required: user's own privileged memberships"
    ):
        return db.scalar(
            select(CompanyMembership.id).where(
                CompanyMembership.user_id == user.id,
                CompanyMembership.is_active.is_(True),
                CompanyMembership.role.in_(PRIVILEGED_COMPANY_ROLES),
            )
        ) is not None


def issue_login_challenge(db: Session, user: User) -> dict:
    row = _security_row(db, user.id)
    if not row.totp_enabled and not mfa_required_for_user(db, user):
        return {"access_token": create_access_token(str(user.id), auth_version=user.auth_version), "token_type": "bearer"}
    # TOTP enabled -> mfa_challenge; required but not yet enrolled ->
    # mfa_enroll, so a privileged user can never obtain a plain access
    # token: they must finish enrollment (setup + setup/verify) first.
    jti = secrets.token_hex(24)
    row.last_challenge_jti = jti
    db.commit()
    now = datetime.now(timezone.utc)
    token = jwt.encode({
        "sub": str(user.id), "iat": now, "exp": now + timedelta(minutes=5),
        "type": "mfa_enroll" if not row.totp_enabled else "mfa_challenge",
        "ver": user.auth_version, "jti": jti,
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
    code: str = Field(min_length=6, max_length=32)


@router.get("/status")
def status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(UserSecurity, user.id)
    return {"enabled": bool(row and row.totp_enabled), "required": mfa_required_for_user(db, user),
            "backup_codes_remaining": len(row.backup_code_hashes) if row else 0}


class MfaDisableInput(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=32)


@router.post("/disable")
def disable_mfa(
    data: MfaDisableInput,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Turn off MFA after fresh verification, unless policy mandates it."""
    if not verify_password(data.password, user.hashed_password):
        raise HTTPException(401, "Password confirmation failed")
    if mfa_required_for_user(db, user):
        raise HTTPException(
            403,
            "Two-factor authentication is required for your role and cannot be disabled",
        )

    row = db.scalar(
        select(UserSecurity)
        .where(UserSecurity.user_id == user.id)
        .with_for_update()
    )
    if row is None or not row.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is not enabled")

    rate_key = f"mfa-disable:{user.id}"
    check_login_attempts([rate_key])
    code = data.code.strip().replace(" ", "")
    backup_hash = _backup_code_hash(code)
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
    return {"enabled": False, "required": mfa_required_for_user(db, user),
            "message": "Two-factor authentication disabled"}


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
    if not verify_password(data.password, user.hashed_password):
        raise HTTPException(401, "Password confirmation failed")

    row = db.scalar(
        select(UserSecurity)
        .where(UserSecurity.user_id == user.id)
        .with_for_update()
    )
    if row is None or not row.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is not enabled")

    rate_key = f"mfa-backup-regenerate:{user.id}"
    check_login_attempts([rate_key])
    secret, was_legacy = _decrypt_with_flag(row.totp_secret_enc)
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
    _reencrypt_if_legacy(row, secret, was_legacy)
    codes = _new_backup_codes()
    row.backup_code_hashes = [_backup_code_hash(item) for item in codes]
    row.last_totp_counter = matched
    db.commit()
    return {"backup_codes": codes, "backup_codes_remaining": len(codes)}


@router.post("/self-setup")
def self_setup(data: SelfSetupInput, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Require fresh proof of the account password before changing a security factor.
    if not verify_password(data.password, user.hashed_password):
        raise HTTPException(401, "Password confirmation failed")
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
    codes = _new_backup_codes()
    row.totp_secret_enc = _encrypt(secret)
    row.pending_secret_enc = None
    row.totp_enabled = True
    row.backup_code_hashes = [_backup_code_hash(code) for code in codes]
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
    codes = _new_backup_codes()
    row.totp_secret_enc = _encrypt(secret)
    row.pending_secret_enc = None
    row.totp_enabled = True
    row.backup_code_hashes = [_backup_code_hash(c) for c in codes]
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
    secret, was_legacy = _decrypt_with_flag(row.totp_secret_enc)
    code = data.code.strip().replace(" ", "")
    backup_hash = _backup_code_hash(code)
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
    # Successful verification (TOTP or backup code): migrate a legacy-key
    # ciphertext to the current separated key.
    _reencrypt_if_legacy(row, secret, was_legacy)
    clear_login_failures(rate_key)
    row.last_challenge_jti = None
    db.commit()
    return {"access_token": create_access_token(str(user.id), mfa_verified=True, auth_version=user.auth_version), "token_type": "bearer"}
