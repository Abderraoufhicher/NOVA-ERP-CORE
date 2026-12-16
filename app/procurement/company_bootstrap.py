"""Narrow, idempotent provisioning for a newly approved company."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.procurement.models import AgentInstructionProfile


DEFAULT_AGENT_KEYS = (
    "procurement_manager",
    "quotation_analysis",
    "negotiation",
    "purchase_orders",
    "supplier_follow_up",
    "inventory_demand_forecasting",
)


def provision_default_agent_profiles(
    db: Session,
    company_id: str,
    actor_user_id: int,
) -> list[AgentInstructionProfile]:
    """Create only the fixed default agent profiles for an approved tenant.

    The caller MUST first authorize the approval, activate the company and its
    administrator membership, and establish that company's tenant context on
    this same Session. This helper deliberately does not grant or establish
    tenant/control-plane privileges itself.
    """
    existing_keys = set(
        db.scalars(
            select(AgentInstructionProfile.agent_key).where(
                AgentInstructionProfile.company_id == company_id,
                AgentInstructionProfile.agent_key.in_(DEFAULT_AGENT_KEYS),
            )
        ).all()
    )
    created = []
    for agent_key in DEFAULT_AGENT_KEYS:
        if agent_key in existing_keys:
            continue
        profile = AgentInstructionProfile(
            company_id=company_id,
            agent_key=agent_key,
            instructions="",
            updated_by=actor_user_id,
        )
        try:
            # A savepoint turns a concurrent unique-key race into a recoverable
            # retry instead of aborting the approval's outer transaction.
            with db.begin_nested():
                db.add(profile)
                db.flush()
            created.append(profile)
        except IntegrityError:
            winner = db.scalar(
                select(AgentInstructionProfile.id).where(
                    AgentInstructionProfile.company_id == company_id,
                    AgentInstructionProfile.agent_key == agent_key,
                )
            )
            if winner is None:
                raise

    return created
