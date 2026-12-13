
import html
import logging
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth_tokens import create_action_token, consume_action_token, hash_action_token
from app.config import settings
from app.db import get_db, platform_access_context
from app.email_service import send_email
from app.models import APIKey, AuthActionToken, PasswordHistory, RevokedAccessToken, User
from app.schemas import (
    ChangePasswordRequest,
    EmailRequest,
    ResetPasswordRequest,
    Token,
    UserCreate,
    UserOut,
    VerifyEmailRequest,
)
from app.security import (
    check_login_attempts,
    check_login_rate_limit,
    clear_login_failures,
    create_access_token,
    get_current_user,
    hash_password,
    record_login_failure,
    verify_password,
    JWT_ALGORITHM,
)


router = APIRouter(prefix="/auth", tags=["Authentication"])
logger = logging.getLogger(__name__)


def get_client_ip(request: Request) -> str:
    if request.client:
        return request.client.host
    return "unknown"


def send_verification_email(user: User, raw_token: str) -> None:
    link = (
        f"{settings.frontend_base_url}"
        f"/verify-email?token={raw_token}"
    )

    safe_name = html.escape(user.full_name)

    text_body = (
        f"Hello {user.full_name},\n\n"
        "Thank you for creating your NOVA account.\n"
        "Please verify your email using this link:\n\n"
        f"{link}\n\n"
        f"This link expires in "
        f"{settings.email_verification_token_minutes} minutes.\n\n"
        "If you did not create this account, ignore this email."
    )

    html_body = f"""
    <html>
      <body>
        <h2>Welcome to NOVA</h2>
        <p>Hello {safe_name},</p>
        <p>Please verify your email address to activate your account.</p>
        <p>
          <a href="{link}"
             style="background:#202a44;color:white;padding:12px 20px;
                    text-decoration:none;border-radius:6px;">
            Verify email
          </a>
        </p>
        <p>This link expires in
        {settings.email_verification_token_minutes} minutes.</p>
        <p>If you did not create this account, ignore this email.</p>
      </body>
    </html>
    """

    send_email(
        recipient=user.email,
        subject="Verify your NOVA account",
        text_body=text_body,
        html_body=html_body,
    )


def send_password_reset_email(user: User, raw_token: str) -> None:
    link = (
        f"{settings.frontend_base_url}"
        f"/reset-password?token={raw_token}"
    )

    safe_name = html.escape(user.full_name)

    text_body = (
        f"Hello {user.full_name},\n\n"
        "We received a request to reset your NOVA password.\n"
        "Use the following link to choose a new password:\n\n"
        f"{link}\n\n"
        f"This link expires in "
        f"{settings.password_reset_token_minutes} minutes.\n\n"
        "If you did not request a password reset, ignore this email."
    )

    html_body = f"""
    <html>
      <body>
        <h2>NOVA password reset</h2>
        <p>Hello {safe_name},</p>
        <p>Use the link below to reset your password.</p>
        <p>
          <a href="{link}"
             style="background:#202a44;color:white;padding:12px 20px;
                    text-decoration:none;border-radius:6px;">
            Reset password
          </a>
        </p>
        <p>This link expires in
        {settings.password_reset_token_minutes} minutes.</p>
        <p>If you did not request this, ignore this email.</p>
      </body>
    </html>
    """

    send_email(
        recipient=user.email,
        subject="Reset your NOVA password",
        text_body=text_body,
        html_body=html_body,
    )


def _assert_password_not_reused(db: Session, user: User, new_password: str) -> None:
    """Reject reuse of the current or last N passwords (batch 7)."""
    if verify_password(new_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="New password must differ from your current password",
        )
    count = settings.password_history_count
    if count <= 0:
        return
    previous = db.scalars(
        select(PasswordHistory)
        .where(PasswordHistory.user_id == user.id)
        .order_by(PasswordHistory.created_at.desc(), PasswordHistory.id.desc())
        .limit(count)
    ).all()
    for row in previous:
        if verify_password(new_password, row.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"New password must not reuse any of your last "
                    f"{count} passwords"
                ),
            )


def _record_password_history(db: Session, user: User, old_hash: str) -> None:
    """Archive the replaced hash and prune beyond the policy count."""
    count = settings.password_history_count
    if count <= 0:
        return
    db.add(PasswordHistory(user_id=user.id, hashed_password=old_hash))
    db.flush()
    rows = db.scalars(
        select(PasswordHistory)
        .where(PasswordHistory.user_id == user.id)
        .order_by(PasswordHistory.created_at.desc(), PasswordHistory.id.desc())
    ).all()
    for stale in rows[count:]:
        db.delete(stale)


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
)
def register(
    data: UserCreate,
    db: Session = Depends(get_db),
):
    # Fail closed: open registration requires an explicit opt-in; a missing
    # platform-owner email must not silently enable it.
    if settings.nova_platform_owner_email or not settings.allow_open_registration:
        raise HTTPException(status_code=410, detail="Open registration is disabled. Use the Create a company request form.")

    email = data.email.strip().lower()

    user = User(
        email=email,
        phone=data.phone,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        # Never honour a client-chosen role: self-registration always
        # creates the safe default role (no store_owner/admin escalation).
        role="client",
        email_verified=False,
    )

    db.add(user)

    try:
        db.flush()

        raw_token = create_action_token(
            db=db,
            user_id=user.id,
            purpose="email_verification",
            expires_minutes=settings.email_verification_token_minutes,
        )

        db.commit()
        db.refresh(user)

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email or phone already registered",
        )

    except Exception:
        db.rollback()
        raise

    try:
        send_verification_email(user, raw_token)
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Your account was created, but the verification email "
                "could not be sent. Configure email delivery and request "
                "a new verification email."
            ),
        ) from error

    return user


@router.post("/login")
def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    email = form.username.strip().lower()

    email_key = f"email:{email}"
    ip_key = f"ip:{get_client_ip(request)}"

    check_login_attempts([email_key, ip_key])

    user = db.scalar(
        select(User).where(User.email == email)
    )

    if (
        not user
        or not verify_password(
            form.password,
            user.hashed_password,
        )
        or not user.is_active
    ):
        record_login_failure([email_key, ip_key])

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email before signing in",
        )

    from app.procurement.models import Company, CompanyMembership

    # Password + email verification already passed; own memberships only.
    with platform_access_context(
        db, justification="login gate: user's own memberships across companies"
    ):
        membership_rows = db.execute(
            select(CompanyMembership, Company)
            .join(Company, Company.id == CompanyMembership.company_id)
            .where(CompanyMembership.user_id == user.id)
        ).all()
    if membership_rows and not any(
        membership.is_active and company.is_active
        for membership, company in membership_rows
    ):
        # Login-gate exemptions (pre-production closure). None of these
        # bypass password, email verification, or MFA below, and none
        # grants company-data access: inactive/pending memberships are
        # still rejected by every company-scoped guard until accepted.
        #
        # 1. Platform owner (fail-closed when the env email is unset):
        #    platform authority must not depend on company membership.
        owner_email = (settings.nova_platform_owner_email or "").strip().lower()
        is_platform_owner = bool(
            owner_email and (user.email or "").strip().lower() == owner_email
        )
        # 2. Holder of a valid pending invite: must be able to sign in
        #    to accept/decline it. Expired/revoked/declined invites and
        #    invites into inactive companies do not exempt.
        now = datetime.now(timezone.utc)

        def _invite_still_valid(membership, company) -> bool:
            if (
                membership.invite_status != "pending"
                or not membership.invite_token_hash
                or not company.is_active
                or membership.invite_expires_at is None
            ):
                return False
            expires_at = membership.invite_expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            return expires_at > now

        has_valid_pending_invite = any(
            _invite_still_valid(membership, company)
            for membership, company in membership_rows
        )
        # 3. Active delegated platform administrator with at least one
        #    scope: same lockout class as the owner.
        has_platform_grant = False
        if not (is_platform_owner or has_valid_pending_invite):
            from app.platform_admin_models import PlatformAdminGrant

            grant = db.scalar(
                select(PlatformAdminGrant).where(
                    PlatformAdminGrant.user_id == user.id,
                    PlatformAdminGrant.is_active.is_(True),
                )
            )
            has_platform_grant = bool(grant and grant.scopes)
        # 4. Active member of a suspended company: may sign in to
        # reach platform support; company data stays blocked by
        # require_membership (company.is_active is False).
        has_suspended_membership = any(
            membership.is_active
            and getattr(company, "status", None) == "suspended"
            for membership, company in membership_rows
        )
        if not (
            is_platform_owner or has_valid_pending_invite or has_platform_grant
            or has_suspended_membership
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your company registration is awaiting NOVA platform approval.",
            )

    clear_login_failures(email_key)

    from app.auth_2fa import issue_login_challenge
    return issue_login_challenge(db, user)


@router.post("/service-token", response_model=Token)
def issue_service_token(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """Issue a revocable 90-day API key to the dedicated service account."""
    email = form.username.strip().lower()
    email_key = f"service-token-email:{email}"
    ip_key = f"service-token-ip:{get_client_ip(request)}"
    check_login_attempts([email_key, ip_key])
    user = db.scalar(select(User).where(User.email == email))
    if (
        user is None
        or user.role != "service"
        or not verify_password(form.password, user.hashed_password)
        or not user.is_active
    ):
        record_login_failure([email_key, ip_key])
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid service account credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    clear_login_failures(email_key)

    raw_key = "nova_" + token_urlsafe(40)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=90)
    db.add(APIKey(
        user_id=user.id,
        name="NOVA service-token",
        key_hash=sha256(raw_key.encode("utf-8")).hexdigest(),
        key_prefix=raw_key[:12],
        expires_at=expires_at,
    ))
    db.commit()
    return Token(
        access_token=raw_key,
        token_type="api_key",
        expires_in=90 * 24 * 60 * 60,
    )


@router.post("/service-token/revoke")
def revoke_service_token(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke the service API key presented with this request."""
    if user.role != "service":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Service account required")

    raw_key = (request.headers.get("X-API-Key") or "").strip()
    if not raw_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Present the API key to revoke it")

    key_hash = sha256(raw_key.encode("utf-8")).hexdigest()
    record = db.scalar(
        select(APIKey).where(
            APIKey.user_id == user.id,
            APIKey.key_hash == key_hash,
        ).with_for_update()
    )
    if record is None or record.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="API key is invalid or already revoked")

    record.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return {"revoked": True}


@router.post("/logout")
def logout(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke the current JWT server-side; API keys remain independently revocable."""
    authorization = request.headers.get("authorization", "")
    raw_token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if raw_token:
        try:
            payload = jwt.decode(raw_token, settings.secret_key, algorithms=[JWT_ALGORITHM])
        except JWTError:
            payload = {}
        token_id = payload.get("jti")
        expires_at = payload.get("exp")
        if token_id and expires_at:
            existing = db.scalar(
                select(RevokedAccessToken).where(RevokedAccessToken.jti == token_id)
            )
            if existing is None:
                db.add(RevokedAccessToken(
                    jti=token_id,
                    user_id=user.id,
                    expires_at=datetime.fromtimestamp(float(expires_at), timezone.utc),
                ))
                db.commit()
    return {"message": "Session revoked. Clear the local session now."}


@router.get("/me")
def me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the authenticated identity and company-scoped roles.

    Platform ownership is determined only by the server-side owner email
    configuration; company membership roles remain independent.
    """
    from app.procurement.models import Company, CompanyMembership

    owner_email = (settings.nova_platform_owner_email or "").strip().lower()
    is_platform_owner = bool(owner_email) and user.email.strip().lower() == owner_email

    from app.platform_admin_models import PlatformAdminGrant
    delegated_grant = db.scalar(
        select(PlatformAdminGrant).where(
            PlatformAdminGrant.user_id == user.id,
            PlatformAdminGrant.is_active.is_(True),
        )
    )
    is_platform_admin = delegated_grant is not None and not is_platform_owner

    with platform_access_context(
        db, justification="auth/me: authenticated user's own memberships"
    ):
        memberships = db.execute(
            select(
                CompanyMembership.company_id,
                Company.name,
                CompanyMembership.role,
                CompanyMembership.is_active,
            )
            .join(Company, Company.id == CompanyMembership.company_id)
            .where(CompanyMembership.user_id == user.id)
            .order_by(Company.name)
        ).all()

    return {
        "id": user.id,
        "email": user.email,
        "email_verified": user.email_verified,
        "phone": user.phone,
        "full_name": user.full_name,
        "role": user.role,
        "is_platform_owner": is_platform_owner,
        "is_platform_admin": is_platform_admin,
        "platform_admin_scopes": delegated_grant.scopes if is_platform_admin else [],
        "platform_role": "platform_owner" if is_platform_owner else ("platform_admin" if is_platform_admin else "account_user"),
        "company_memberships": [
            {
                "company_id": company_id,
                "company_name": company_name,
                "role": membership_role,
                "is_active": is_active,
            }
            for company_id, company_name, membership_role, is_active in memberships
        ],
    }


@router.post("/verify-email")
def verify_email(
    data: VerifyEmailRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    check_login_rate_limit([
        f"verify-ip:{get_client_ip(request)}"
    ])

    action_token = consume_action_token(
        db=db,
        raw_token=data.token,
        purpose="email_verification",
    )

    if action_token is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification link",
        )

    user = db.get(User, action_token.user_id)

    if user is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid verification link",
        )

    user.email_verified = True

    db.commit()

    return {
        "message": "Email verified successfully. You can now sign in."
    }


@router.post("/resend-verification", status_code=202)
def resend_verification(
    data: EmailRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    email = data.email.strip().lower()

    check_login_rate_limit([
        f"resend-email:{email}",
        f"resend-ip:{get_client_ip(request)}",
    ])

    generic_response = {
        "message": (
            "If the account exists and needs verification, "
            "a verification email will be sent."
        )
    }

    user = db.scalar(
        select(User).where(User.email == email)
    )

    if user is None:
        logger.info("Verification email skipped: account not found")
        return generic_response

    if user.email_verified:
        logger.info("Verification email skipped: account already verified")
        return generic_response

    raw_token = create_action_token(
        db=db,
        user_id=user.id,
        purpose="email_verification",
        expires_minutes=settings.email_verification_token_minutes,
    )

    db.commit()

    logger.info("Verification email attempt started")

    try:
        send_verification_email(user, raw_token)
        logger.info("Verification email handoff completed")
    except RuntimeError:
        logger.warning(
            "Verification email attempt failed; see SMTP log"
        )

    return generic_response


@router.post("/forgot-password", status_code=202)
def forgot_password(
    data: EmailRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    email = data.email.strip().lower()

    check_login_rate_limit([
        f"forgot-email:{email}",
        f"forgot-ip:{get_client_ip(request)}",
    ])

    generic_response = {
        "message": (
            "If an account exists for this email, "
            "password reset instructions will be sent."
        )
    }

    user = db.scalar(
        select(User).where(User.email == email)
    )

    if user is None:
        logger.info(
            "Password reset email skipped: account not found"
        )
        return generic_response

    if not user.email_verified:
        logger.info(
            "Password reset email skipped: account email is not verified"
        )
        return generic_response

    raw_token = create_action_token(
        db=db,
        user_id=user.id,
        purpose="password_reset",
        expires_minutes=settings.password_reset_token_minutes,
    )

    db.commit()

    logger.info("Password reset email attempt started")

    try:
        send_password_reset_email(user, raw_token)
        logger.info("Password reset email handoff completed")
    except RuntimeError:
        logger.warning(
            "Password reset email attempt failed; see SMTP log"
        )

    return generic_response


@router.post("/reset-password")
def reset_password(
    data: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    check_login_rate_limit([
        f"reset-ip:{get_client_ip(request)}"
    ])

    # Validate reuse before consuming the single-use token, so a
    # rejected password does not burn the reset link.
    peeked = db.scalar(
        select(AuthActionToken).where(
            AuthActionToken.token_hash == hash_action_token(data.token),
            AuthActionToken.purpose == "password_reset",
            AuthActionToken.used_at.is_(None),
        )
    )
    if peeked is not None:
        peeked_user = db.get(User, peeked.user_id)
        if peeked_user is not None and peeked_user.email_verified:
            _assert_password_not_reused(db, peeked_user, data.new_password)

    action_token = consume_action_token(
        db=db,
        raw_token=data.token,
        purpose="password_reset",
    )

    if action_token is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset link",
        )

    user = db.get(User, action_token.user_id)

    if user is None or not user.email_verified:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid password reset request",
        )

    _record_password_history(db, user, user.hashed_password)
    user.hashed_password = hash_password(data.new_password)
    # Invalidate all JWT sessions and service API keys after credential recovery.
    user.auth_version += 1
    now = datetime.now(timezone.utc)
    active_api_keys = db.scalars(
        select(APIKey).where(
            APIKey.user_id == user.id,
            APIKey.revoked_at.is_(None),
        ).with_for_update()
    ).all()
    for api_key in active_api_keys:
        api_key.revoked_at = now

    outstanding_tokens = db.scalars(
        select(AuthActionToken).where(
            AuthActionToken.user_id == user.id,
            AuthActionToken.purpose == "password_reset",
            AuthActionToken.used_at.is_(None),
        )
    ).all()

    for token in outstanding_tokens:
        token.used_at = action_token.used_at

    db.commit()

    return {
        "message": "Password reset successfully. Please sign in."
    }


@router.post("/change-password")
def change_password(
    data: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change own password: policy + history + session invalidation.

    Rate-limited like login; a wrong current password records a
    login failure. On success every JWT/API key is invalidated
    (auth_version bump), including the caller's -- sign in again.
    """
    keys = [f"change-password-user:{user.id}",
            f"change-password-ip:{get_client_ip(request)}"]
    check_login_attempts(keys)
    if not verify_password(data.current_password, user.hashed_password):
        record_login_failure(keys)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    _assert_password_not_reused(db, user, data.new_password)
    _record_password_history(db, user, user.hashed_password)
    user.hashed_password = hash_password(data.new_password)
    user.auth_version += 1
    now = datetime.now(timezone.utc)
    for api_key in db.scalars(
        select(APIKey).where(
            APIKey.user_id == user.id,
            APIKey.revoked_at.is_(None),
        ).with_for_update()
    ).all():
        api_key.revoked_at = now
    db.commit()
    return {"message": "Password changed successfully. Please sign in again."}
