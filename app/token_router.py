"""Self-service lifecycle management for hashed NOVA API keys."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import APIKey, User
from app.schemas import APIKeyCreate, APIKeyCreated, APIKeyOut
from app.security import get_current_user

router = APIRouter(prefix="/tokens", tags=["API tokens"])


@router.post("", response_model=APIKeyCreated, status_code=status.HTTP_201_CREATED)
def create_api_key(
    payload: APIKeyCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    raw_key = "nova_" + token_urlsafe(40)
    now = datetime.now(timezone.utc)
    expires_at = (
        now + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days is not None
        else None
    )
    record = APIKey(
        user_id=user.id,
        name=payload.name.strip(),
        key_hash=sha256(raw_key.encode("utf-8")).hexdigest(),
        key_prefix=raw_key[:12],
        expires_at=expires_at,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    # APIKeyCreated includes the one-time raw api_key field, which is not an
    # ORM column. Validate the ORM record against APIKeyOut, then add the
    # raw secret only to this creation response; it is never persisted.
    result = APIKeyOut.model_validate(record).model_dump()
    result["api_key"] = raw_key
    return result


@router.get("", response_model=list[APIKeyOut])
def list_api_keys(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list(
        db.scalars(
            select(APIKey)
            .where(APIKey.user_id == user.id)
            .order_by(APIKey.created_at.desc(), APIKey.id.desc())
        ).all()
    )


@router.delete("/{token_id}")
def revoke_api_key(
    token_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    record = db.scalar(
        select(APIKey).where(
            APIKey.id == token_id,
            APIKey.user_id == user.id,
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="API token not found")
    if record.revoked_at is None:
        record.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": record.id, "revoked": True}
