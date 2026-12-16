import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import User
from app.procurement.models import AgentInstructionProfile, Company
from app.procurement.company_bootstrap import (
    DEFAULT_AGENT_KEYS,
    provision_default_agent_profiles,
)


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        bind=engine,
        tables=[
            User.__table__,
            Company.__table__,
            AgentInstructionProfile.__table__,
        ],
    )
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(
        bind=engine,
        tables=[
            AgentInstructionProfile.__table__,
            Company.__table__,
            User.__table__,
        ],
    )
    engine.dispose()


def test_company_bootstrap_creates_only_fixed_default_profiles(db):
    user = User(
        email="bootstrap@example.com",
        full_name="Bootstrap Owner",
        hashed_password="test-hash",
        role="client",
    )
    company = Company(name="Approved Tenant", is_active=True)
    other_company = Company(name="Other Tenant", is_active=True)
    db.add_all([user, company, other_company])
    db.flush()

    existing = AgentInstructionProfile(
        company_id=company.id,
        agent_key="procurement_manager",
        instructions="Keep the approved custom instructions.",
        updated_by=user.id,
    )
    unrelated = AgentInstructionProfile(
        company_id=other_company.id,
        agent_key="custom_agent",
        instructions="Do not touch another tenant.",
        updated_by=user.id,
    )
    db.add_all([existing, unrelated])
    db.flush()

    created = provision_default_agent_profiles(db, company.id, user.id)
    assert len(created) == len(DEFAULT_AGENT_KEYS) - 1
    assert {row.agent_key for row in created} == (
        set(DEFAULT_AGENT_KEYS) - {"procurement_manager"}
    )

    db.commit()
    provisioned = db.scalars(
        select(AgentInstructionProfile).where(
            AgentInstructionProfile.company_id == company.id
        )
    ).all()
    assert {row.agent_key for row in provisioned} == set(DEFAULT_AGENT_KEYS)
    assert next(
        row for row in provisioned if row.agent_key == "procurement_manager"
    ).instructions == "Keep the approved custom instructions."

    # Retry/replay is idempotent and does not touch another tenant.
    assert provision_default_agent_profiles(db, company.id, user.id) == []
    db.commit()
    other_rows = db.scalars(
        select(AgentInstructionProfile).where(
            AgentInstructionProfile.company_id == other_company.id
        )
    ).all()
    assert [(row.agent_key, row.instructions) for row in other_rows] == [
        ("custom_agent", "Do not touch another tenant.")
    ]
