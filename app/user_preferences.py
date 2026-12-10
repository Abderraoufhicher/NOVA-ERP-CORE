"""Account-scoped interface preferences synchronized across devices."""

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import DateTime, ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, get_db
from app.models import User
from app.security import get_current_user
from app.language_registry import SUPPORTED_NOVA_LANGUAGES


class UserUIPreferences(Base):
    __tablename__ = "user_ui_preferences"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    language: Mapped[str | None] = mapped_column(String(5))
    theme: Mapped[str | None] = mapped_column(String(10))
    palette: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class UIPreferencesUpdate(BaseModel):
    language: str | None = Field(default=None)
    theme: str | None = Field(default=None)
    palette: dict[str, str] | None = Field(default=None)

    @field_validator("language")
    @classmethod
    def validate_language(cls, value):
        if value is not None and value not in SUPPORTED_NOVA_LANGUAGES:
            raise ValueError("Unsupported language")
        return value

    @field_validator("theme")
    @classmethod
    def validate_theme(cls, value):
        if value is not None and value not in ("light", "dark"):
            raise ValueError("Unsupported theme")
        return value

    @field_validator("palette")
    @classmethod
    def validate_palette(cls, value):
        if value is None:
            return None
        allowed = {
            "primary", "primaryDark", "primarySoft", "background", "surface",
            "surfaceAlt", "surfaceRaised", "text", "muted", "border",
            "success", "danger", "sidebarActive",
        }
        if len(value) > len(allowed) or any(key not in allowed for key in value):
            raise ValueError("Unsupported palette setting")
        if any(not isinstance(color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color) for color in value.values()):
            raise ValueError("Palette colors must be six-digit hexadecimal values")
        return value


router = APIRouter(prefix="/users/me/preferences", tags=["User Preferences"])


def serialize(row):
    if row is None:
        return {"language": None, "theme": None, "palette": None}
    return {
        "language": row.language,
        "theme": row.theme,
        "palette": row.palette,
        "updated_at": row.updated_at,
    }


@router.get("")
def get_my_ui_preferences(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return serialize(db.get(UserUIPreferences, user.id))


@router.put("")
def update_my_ui_preferences(
    payload: UIPreferencesUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.get(UserUIPreferences, user.id)
    if row is None:
        row = UserUIPreferences(user_id=user.id)
        db.add(row)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return serialize(row)
