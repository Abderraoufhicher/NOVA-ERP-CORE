
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Lock
from uuid import uuid4

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import APIKey, RevokedAccessToken, User


pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
)

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/auth/login", auto_error=False
)

JWT_ALGORITHM = "HS256"

_login_attempts: dict[str, deque[datetime]] = defaultdict(deque)
_login_attempts_lock = Lock()

_redis_client = None
_redis_client_url = None


_REDIS_CONSUME_SCRIPT = """
local window = tonumber(ARGV[1])
local now = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

for i, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)

    if redis.call('ZCARD', key) >= limit then
        return 0
    end
end

for i, key in ipairs(KEYS) do
    redis.call('ZADD', key, now, member .. ':' .. i)
    redis.call('EXPIRE', key, window + 1)
end

return 1
"""


_REDIS_CHECK_SCRIPT = """
local window = tonumber(ARGV[1])
local now = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])

for i, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)

    if redis.call('ZCARD', key) >= limit then
        return 0
    end
end

return 1
"""


_REDIS_RECORD_FAILURE_SCRIPT = """
local window = tonumber(ARGV[1])
local now = tonumber(ARGV[2])
local member = ARGV[3]

for i, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
    redis.call('ZADD', key, now, member .. ':' .. i)
    redis.call('EXPIRE', key, window + 1)
end

return 1
"""


def _rate_limit_keys(keys: list[str]) -> list[str]:
    return [
        f"nova:login:{sha256(key.encode()).hexdigest()}"
        for key in keys
    ]


def _get_redis_client():
    global _redis_client, _redis_client_url

    if not settings.rate_limit_redis_url:
        return None

    if (
        _redis_client is None
        or _redis_client_url != settings.rate_limit_redis_url
    ):
        from redis import Redis

        _redis_client = Redis.from_url(
            settings.rate_limit_redis_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )

        _redis_client_url = settings.rate_limit_redis_url

    return _redis_client


def _prune_memory_attempts(now: datetime) -> None:
    cutoff = now - timedelta(
        seconds=settings.login_rate_limit_window_seconds
    )

    for key in list(_login_attempts):
        while (
            _login_attempts[key]
            and _login_attempts[key][0] <= cutoff
        ):
            _login_attempts[key].popleft()

        if not _login_attempts[key]:
            del _login_attempts[key]


def _raise_rate_limit_error() -> None:
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many login attempts. Please try again later.",
        headers={
            "Retry-After": str(
                settings.login_rate_limit_window_seconds
            )
        },
    )


def check_login_attempts(keys: list[str]) -> None:
    """
    Check existing failed login attempts without consuming one.
    """

    now = datetime.now(timezone.utc)
    redis_client = _get_redis_client()

    if redis_client is not None:
        try:
            allowed = redis_client.eval(
                _REDIS_CHECK_SCRIPT,
                len(keys),
                *_rate_limit_keys(keys),
                settings.login_rate_limit_window_seconds,
                now.timestamp(),
                settings.login_rate_limit_attempts,
            )
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Login protection is temporarily unavailable",
            ) from error

        if not allowed:
            _raise_rate_limit_error()

        return

    with _login_attempts_lock:
        _prune_memory_attempts(now)

        if any(
            len(_login_attempts[key])
            >= settings.login_rate_limit_attempts
            for key in keys
        ):
            _raise_rate_limit_error()


def record_login_failure(keys: list[str]) -> None:
    """
    Record failed login attempts only.
    """

    now = datetime.now(timezone.utc)
    redis_client = _get_redis_client()

    if redis_client is not None:
        try:
            redis_client.eval(
                _REDIS_RECORD_FAILURE_SCRIPT,
                len(keys),
                *_rate_limit_keys(keys),
                settings.login_rate_limit_window_seconds,
                now.timestamp(),
                uuid4().hex,
            )
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Login protection is temporarily unavailable",
            ) from error

        return

    with _login_attempts_lock:
        _prune_memory_attempts(now)

        for key in keys:
            _login_attempts[key].append(now)


def check_login_rate_limit(keys: list[str]) -> None:
    """
    Atomically check and consume one request attempt.
    Used by verification and password recovery endpoints.
    """

    now = datetime.now(timezone.utc)
    redis_client = _get_redis_client()

    if redis_client is not None:
        try:
            allowed = redis_client.eval(
                _REDIS_CONSUME_SCRIPT,
                len(keys),
                *_rate_limit_keys(keys),
                settings.login_rate_limit_window_seconds,
                now.timestamp(),
                settings.login_rate_limit_attempts,
                uuid4().hex,
            )
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Login protection is temporarily unavailable",
            ) from error

        if not allowed:
            _raise_rate_limit_error()

        return

    with _login_attempts_lock:
        _prune_memory_attempts(now)

        if any(
            len(_login_attempts[key])
            >= settings.login_rate_limit_attempts
            for key in keys
        ):
            _raise_rate_limit_error()

        for key in keys:
            _login_attempts[key].append(now)


def clear_login_failures(key: str) -> None:
    redis_client = _get_redis_client()

    if redis_client is not None:
        try:
            redis_client.delete(
                *_rate_limit_keys([key])
            )
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Login protection is temporarily unavailable",
            ) from error

        return

    with _login_attempts_lock:
        _login_attempts.pop(key, None)


def hash_password(password: str) -> str:
    if len(password.encode("utf-8")) > 72:
        raise ValueError(
            "Password must be at most 72 UTF-8 bytes"
        )

    return pwd_context.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        if len(password.encode("utf-8")) > 72:
            return False

        return pwd_context.verify(password, hashed)

    except (ValueError, TypeError):
        return False


def create_access_token(
    sub: str,
    expires_minutes: int | None = None,
    token_type: str = "access",
    mfa_verified: bool = False,
    auth_version: int = 0,
) -> str:
    now = datetime.now(timezone.utc)
    lifetime = expires_minutes or settings.access_token_expire_minutes
    expire = now + timedelta(minutes=lifetime)
    payload = {
        "sub": sub,
        "iat": now,
        "exp": expire,
        "type": token_type,
        "mfa": mfa_verified,
        "ver": auth_version,
        "jti": uuid4().hex,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)


def _service_path_allowed(path: str, method: str) -> bool:
    """Allow the central agent principal only its narrow, tenant-scoped API."""
    method = method.upper()
    if path == "/agent-service/companies" and method == "GET":
        return True
    path_parts = path.split("/")
    if (
        method == "GET"
        and len(path_parts) == 5
        and path_parts[1] == "agent-service"
        and path_parts[2] == "companies"
        and bool(path_parts[3])
        and path_parts[4] == "historical-prices"
    ):
        return True
    if path == "/agent-service/events" and method == "POST":
        return True
    if path == "/auth/me" and method == "GET":
        return True
    return path == "/auth/service-token/revoke" and method == "POST"


# API keys are long-lived bearer credentials: they must never manage
# credentials, administer the platform, or change 2FA settings. Those
# actions require an interactive (JWT) session.
_API_KEY_FORBIDDEN_PREFIXES = ("/tokens", "/platform-admin", "/auth/2fa")


def _api_key_path_forbidden(path: str) -> bool:
    return any(
        path == prefix or path.startswith(prefix + "/")
        for prefix in _API_KEY_FORBIDDEN_PREFIXES
    )


def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    api_key: str | None = Header(default=None, alias="X-API-Key"),
    db: Session = Depends(get_db),
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    user = None
    payload = {}
    if api_key:
        key_hash = sha256(api_key.encode("utf-8")).hexdigest()
        record = db.scalar(select(APIKey).where(APIKey.key_hash == key_hash))
        now = datetime.now(timezone.utc)
        if record is None or record.revoked_at is not None:
            raise credentials_error
        expiry = record.expires_at
        # Legacy keys issued without an expiry are treated as expired:
        # API keys must always have a bounded lifetime.
        if expiry is None:
            raise credentials_error
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= now:
            raise credentials_error
        user = db.get(User, record.user_id)
        if user is None or not user.is_active:
            raise credentials_error
        record.last_used_at = now
        db.commit()
    elif token:
        try:
            payload = jwt.decode(
                token,
                settings.secret_key,
                algorithms=[JWT_ALGORITHM],
            )
            # MFA enrollment/challenge JWTs are intentionally limited-purpose
            # credentials and must never authenticate ordinary API requests.
            if payload.get("type") != "access":
                raise credentials_error
            user_id = payload.get("sub")
            if not isinstance(user_id, str) or not user_id.isdecimal():
                raise credentials_error
            token_id = payload.get("jti")
            if token_id and db.scalar(
                select(RevokedAccessToken.id).where(
                    RevokedAccessToken.jti == token_id,
                    RevokedAccessToken.expires_at > datetime.now(timezone.utc),
                )
            ) is not None:
                raise credentials_error
            user = db.get(User, int(user_id))
            if user is not None and payload.get("ver", 0) != user.auth_version:
                raise credentials_error
        except (JWTError, ValueError, TypeError, OverflowError):
            raise credentials_error
    else:
        raise credentials_error

    if user is None or not user.is_active:
        raise credentials_error

    request.state.auth_method = "api_key" if api_key else "jwt"

    if api_key and _api_key_path_forbidden(request.url.path):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API keys cannot access credential, platform-admin, or two-factor management endpoints",
        )

    if user.role != "service":
        from app.auth_2fa import mfa_required_for_user
        from app.models import UserSecurity
        security_record = db.get(UserSecurity, user.id)
        if (mfa_required_for_user(db, user) or (security_record is not None and security_record.totp_enabled)) and payload.get("mfa") is not True:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Two-factor authentication is required. Please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    if user.role == "service" and not _service_path_allowed(request.url.path, request.method):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Service accounts are restricted to the tenant-scoped agent-service API",
        )

    return user


def require_roles(*roles: str):
    def checker(
        user: User = Depends(get_current_user),
    ) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions",
            )

        return user

    return checker
