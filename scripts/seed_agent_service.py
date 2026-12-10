"""Provision the one central NOVA procurement agent service identity.

The service principal is platform-scoped, not a member of any customer company.
Customer company access is validated per request by the dedicated agent-service
API; no AGENTS_SERVICE_COMPANY_IDS list or company memberships are required.
"""
import os

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import User
from app.procurement.models import CompanyMembership
from app.security import hash_password

SERVICE_EMAIL = "agents-service@nova.local"


def main() -> None:
    password = os.getenv("AGENTS_SERVICE_PASSWORD", "")
    if len(password) < 16 or len(password.encode("utf-8")) > 72:
        print("Agent service seed skipped: AGENTS_SERVICE_PASSWORD is not configured safely.")
        return

    db = SessionLocal()
    try:
        user = db.scalar(select(User).where(User.email == SERVICE_EMAIL))
        if user is None:
            user = User(
                phone="NOVA-SVC-AGENT",
                email=SERVICE_EMAIL,
                email_verified=True,
                full_name="NOVA Central Procurement Agents",
                hashed_password=hash_password(password),
                role="service",
            )
            db.add(user)
            db.flush()
        elif user.role != "service":
            raise SystemExit(
                f"{SERVICE_EMAIL} already exists with role {user.role!r}; refusing to change another account."
            )
        else:
            user.email_verified = True
            user.hashed_password = hash_password(password)

        # A central service principal must never be represented as a company
        # employee. Retire legacy memberships instead of adding all tenants.
        memberships = db.scalars(
            select(CompanyMembership).where(CompanyMembership.user_id == user.id)
        ).all()
        for membership in memberships:
            membership.is_active = False

        db.commit()
        active_memberships = db.scalar(
            select(func.count())
            .select_from(CompanyMembership)
            .where(
                CompanyMembership.user_id == user.id,
                CompanyMembership.is_active.is_(True),
            )
        ) or 0
        print("Central agent service identity is ready.")
        if active_memberships:
            print(
                "WARNING: {} active legacy company memberships remain; "
                "agent-service routes do not rely on them.".format(active_memberships)
            )
        else:
            print("Verified: 0 active company memberships; tenant access is checked per request.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
