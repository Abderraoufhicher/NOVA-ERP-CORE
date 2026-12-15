"""Project Management Batch 1: team, phases, milestones, documents,
notes and history, on the same prefix as enterprise_projects.

Permissions: the central ``projects`` matrix plus assignment scoping.
Structure (team/phases/milestones) is managed by company_admin /
general_manager / operations_manager / project_manager (a project
manager only on scoped projects). Assigned engineers/employees may
contribute notes/documents and update progress of work assigned to
them; they cannot change structure, budgets or lifecycle. Every
mutation writes a project event + generic audit row in the same
transaction; assignments and status changes notify via the existing
notification system. See docs/PROJECT-MANAGEMENT-ASSESSMENT.md.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256

from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Query, Response,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.enterprise_foundation import notify
from app.models import User
from app.procurement.enterprise_projects import (
    NO_FINANCIALS_ROLES, PROJECT_MANAGE_ROLES, SCOPED_ROLES, _access,
    _commit, _d, _event, _get_project, _is_assigned,
    _notify_project, _project_out, _s,
)
from app.procurement.hr_workflow import EmployeeProfile
from app.procurement.models import CompanyMembership
from app.procurement.project_models import (
    DOCUMENT_TYPES, MILESTONE_STATUSES, PHASE_STATUSES, TEAM_ROLES,
    Project, ProjectDocument, ProjectEvent, ProjectMilestone,
    ProjectMilestoneAssignee, ProjectNote, ProjectPhase,
    ProjectPhaseAssignee, ProjectTeamAssignment,
)
from app.security import get_current_user

router = APIRouter(
    prefix="/procurement/companies/{company_id}/projects",
    tags=["Projects"],
)

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024


# ------------------------------------------------------------------ helpers
def _read_project(db, company_id, project_id, user):
    membership = _access(db, company_id, user, "read")
    project = _get_project(db, company_id, project_id, membership, user)
    return membership, project


def _manage_project(db, company_id, project_id, user):
    membership, project = _read_project(db, company_id, project_id, user)
    if membership.role not in PROJECT_MANAGE_ROLES:
        raise HTTPException(
            403, "Only company admin, general/operations manager or "
                 "the project manager may manage project structure")
    if project.status in ("completed", "cancelled", "archived"):
        raise HTTPException(
            422, f"A {project.status} project is read-only")
    return membership, project


def _contribute_project(db, company_id, project_id, user):
    membership, project = _read_project(db, company_id, project_id, user)
    if not (
        membership.role in PROJECT_MANAGE_ROLES
        or membership.role in SCOPED_ROLES
        or project.manager_user_id == user.id
    ):
        raise HTTPException(
            403, "Only the project team may contribute to this project")
    if project.status in ("cancelled", "archived"):
        raise HTTPException(
            422, f"A {project.status} project is read-only")
    return membership, project


def _member(db, company_id, membership_id):
    member = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.id == membership_id,
        CompanyMembership.is_active.is_(True)))
    if member is None:
        raise HTTPException(
            422, "Member is not an active member of this company")
    return member


def _members(db, company_id, membership_ids):
    ids = list(dict.fromkeys(membership_ids or []))
    return [_member(db, company_id, mid) for mid in ids]


def _member_info(db, company_id, membership_ids):
    if not membership_ids:
        return {}
    rows = db.execute(
        select(CompanyMembership, User)
        .join(User, User.id == CompanyMembership.user_id)
        .where(CompanyMembership.company_id == company_id,
               CompanyMembership.id.in_(membership_ids))).all()
    departments = {
        p.membership_id: p.department
        for p in db.scalars(select(EmployeeProfile).where(
            EmployeeProfile.company_id == company_id,
            EmployeeProfile.membership_id.in_(membership_ids))).all()
    }
    return {
        member.id: {
            "membership_id": member.id, "user_id": member.user_id,
            "name": user.full_name, "email": user.email,
            "company_role": member.role,
            "department": departments.get(member.id),
        }
        for member, user in rows
    }


def _check_dates(start, end, label=""):
    if start and end and end < start:
        raise HTTPException(
            422, f"{label}end date is before its start date")


def _overlaps(a_start, a_end, b_start, b_end):
    return (a_start is None or b_end is None or a_start <= b_end) and \
        (b_start is None or a_end is None or b_start <= a_end)


def _check_allocation(db, company_id, membership_id, allocation,
                      start, end, exclude_id=None):
    rows = db.scalars(select(ProjectTeamAssignment).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.membership_id == membership_id,
        ProjectTeamAssignment.is_active.is_(True))).all()
    total = _d(allocation)
    for row in rows:
        if row.id == exclude_id:
            continue
        if _overlaps(start, end, row.start_date, row.end_date):
            total += _d(row.allocation_percent)
    if total > 100:
        raise HTTPException(
            422, "Over-allocation: overlapping active assignments "
                 f"would total {_s(total)}% (maximum 100%)")


def _phase(db, company_id, project_id, phase_id, lock=False):
    stmt = select(ProjectPhase).where(
        ProjectPhase.company_id == company_id,
        ProjectPhase.project_id == project_id,
        ProjectPhase.id == phase_id)
    if lock:
        stmt = stmt.with_for_update()
    phase = db.scalar(stmt)
    if phase is None:
        raise HTTPException(404, "Phase not found")
    return phase


def _milestone(db, company_id, project_id, milestone_id, lock=False):
    stmt = select(ProjectMilestone).where(
        ProjectMilestone.company_id == company_id,
        ProjectMilestone.project_id == project_id,
        ProjectMilestone.id == milestone_id)
    if lock:
        stmt = stmt.with_for_update()
    row = db.scalar(stmt)
    if row is None:
        raise HTTPException(404, "Milestone not found")
    return row


def _check_cycle(db, company_id, model, row_id, predecessor_id, label):
    seen, current = set(), predecessor_id
    while current:
        if current == row_id or current in seen:
            raise HTTPException(
                422, f"{label} dependency would create a cycle")
        seen.add(current)
        parent = db.get(model, current)
        if parent is None or parent.company_id != company_id:
            raise HTTPException(422, f"Predecessor {label} not found")
        current = (parent.predecessor_phase_id
                   if model is ProjectPhase
                   else parent.predecessor_milestone_id)


def _replace_assignees(db, company_id, model, fk_field, parent_id,
                       members, role_field, role_value=None):
    db.query(model).filter(
        model.company_id == company_id,
        getattr(model, fk_field) == parent_id).delete(
        synchronize_session=False)
    db.flush()
    for member in members:
        db.add(model(company_id=company_id, membership_id=member.id,
                     **{fk_field: parent_id, role_field: role_value}))


def _assignees_out(db, company_id, model, fk_field, parent_id, role_field):
    rows = db.scalars(select(model).where(
        model.company_id == company_id,
        getattr(model, fk_field) == parent_id)).all()
    info = _member_info(db, company_id, [r.membership_id for r in rows])
    return [{**info.get(r.membership_id,
                         {"membership_id": r.membership_id}),
             "role": getattr(r, role_field)} for r in rows]


# ------------------------------------------------------------------ schemas
class TeamAssignCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    membership_id: str = Field(max_length=36)
    role_on_project: str = Field(
        default="member",
        pattern="^(" + "|".join(TEAM_ROLES) + ")$")
    responsibilities: str | None = Field(default=None, max_length=2000)
    allocation_percent: Decimal = Field(
        default=Decimal("100"), gt=0, le=100,
        max_digits=9, decimal_places=4)
    start_date: date | None = None
    end_date: date | None = None


class TeamAssignUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    role_on_project: str | None = Field(
        default=None, pattern="^(" + "|".join(TEAM_ROLES) + ")$")
    responsibilities: str | None = Field(default=None, max_length=2000)
    allocation_percent: Decimal | None = Field(
        default=None, gt=0, le=100, max_digits=9, decimal_places=4)
    start_date: date | None = None
    end_date: date | None = None
    is_active: bool | None = None


class PhaseCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=4000)
    sequence: int = Field(default=0, ge=0, le=10000)
    status: str = Field(
        default="not_started",
        pattern="^(" + "|".join(PHASE_STATUSES) + ")$")
    planned_start_date: date | None = None
    planned_end_date: date | None = None
    budget_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    progress_percent: Decimal = Field(
        default=Decimal("0"), ge=0, le=100,
        max_digits=9, decimal_places=4)
    weight_percent: Decimal = Field(
        default=Decimal("0"), ge=0, le=100,
        max_digits=9, decimal_places=4)
    predecessor_phase_id: str | None = Field(default=None, max_length=36)
    lag_days: int = Field(default=0, ge=0, le=3650)
    lead_membership_id: str | None = Field(default=None, max_length=36)
    assignee_membership_ids: list[str] = Field(
        default_factory=list, max_length=100)


class PhaseUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=4000)
    sequence: int | None = Field(default=None, ge=0, le=10000)
    status: str | None = Field(
        default=None, pattern="^(" + "|".join(PHASE_STATUSES) + ")$")
    planned_start_date: date | None = None
    planned_end_date: date | None = None
    actual_start_date: date | None = None
    actual_end_date: date | None = None
    budget_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    progress_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=9, decimal_places=4)
    weight_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=9, decimal_places=4)
    predecessor_phase_id: str | None = Field(default=None, max_length=36)
    lag_days: int | None = Field(default=None, ge=0, le=3650)
    lead_membership_id: str | None = Field(default=None, max_length=36)
    assignee_membership_ids: list[str] | None = Field(
        default=None, max_length=100)


class MilestoneCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=4000)
    phase_id: str | None = Field(default=None, max_length=36)
    due_date: date | None = None
    status: str = Field(
        default="pending",
        pattern="^(" + "|".join(MILESTONE_STATUSES) + ")$")
    budget_amount: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=18, decimal_places=4)
    progress_percent: Decimal = Field(
        default=Decimal("0"), ge=0, le=100,
        max_digits=9, decimal_places=4)
    predecessor_milestone_id: str | None = Field(
        default=None, max_length=36)
    assignee_membership_ids: list[str] = Field(
        default_factory=list, max_length=100)


class MilestoneUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=4000)
    phase_id: str | None = Field(default=None, max_length=36)
    due_date: date | None = None
    status: str | None = Field(
        default=None, pattern="^(" + "|".join(MILESTONE_STATUSES) + ")$")
    budget_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=18, decimal_places=4)
    progress_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=9, decimal_places=4)
    predecessor_milestone_id: str | None = Field(
        default=None, max_length=36)
    assignee_membership_ids: list[str] | None = Field(
        default=None, max_length=100)


class NoteCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=8000)
    phase_id: str | None = Field(default=None, max_length=36)
    is_pinned: bool = False


class NoteUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    body: str | None = Field(default=None, min_length=1, max_length=8000)
    is_pinned: bool | None = None


# ------------------------------------------------------------------ output
def _team_out(db, row):
    info = _member_info(db, row.company_id, [row.membership_id])
    return {
        "id": row.id, "project_id": row.project_id,
        **info.get(row.membership_id,
                   {"membership_id": row.membership_id,
                    "user_id": row.user_id}),
        "role_on_project": row.role_on_project,
        "responsibilities": row.responsibilities,
        "allocation_percent": _s(row.allocation_percent),
        "start_date": row.start_date, "end_date": row.end_date,
        "is_active": bool(row.is_active),
        "assigned_by": row.assigned_by,
        "created_at": row.created_at, "updated_at": row.updated_at,
    }


def _phase_out(db, row):
    return {
        "id": row.id, "project_id": row.project_id, "code": row.code,
        "name": row.name, "description": row.description,
        "sequence": row.sequence, "status": row.status,
        "planned_start_date": row.planned_start_date,
        "planned_end_date": row.planned_end_date,
        "actual_start_date": row.actual_start_date,
        "actual_end_date": row.actual_end_date,
        "budget_amount": _s(row.budget_amount),
        "progress_percent": _s(row.progress_percent),
        "weight_percent": _s(row.weight_percent),
        "predecessor_phase_id": row.predecessor_phase_id,
        "lag_days": row.lag_days,
        "lead_membership_id": row.lead_membership_id,
        "assignees": _assignees_out(
            db, row.company_id, ProjectPhaseAssignee, "phase_id",
            row.id, "role_on_phase"),
        "created_at": row.created_at, "updated_at": row.updated_at,
    }


def _milestone_out(db, row):
    return {
        "id": row.id, "project_id": row.project_id,
        "phase_id": row.phase_id, "name": row.name,
        "description": row.description, "due_date": row.due_date,
        "status": row.status, "budget_amount": _s(row.budget_amount),
        "progress_percent": _s(row.progress_percent),
        "predecessor_milestone_id": row.predecessor_milestone_id,
        "achieved_at": row.achieved_at, "achieved_by": row.achieved_by,
        "assignees": _assignees_out(
            db, row.company_id, ProjectMilestoneAssignee, "milestone_id",
            row.id, "role_on_milestone"),
        "created_at": row.created_at, "updated_at": row.updated_at,
    }


def _document_out(row):
    return {
        "id": row.id, "project_id": row.project_id,
        "phase_id": row.phase_id, "title": row.title,
        "document_type": row.document_type, "version": row.version,
        "original_filename": row.original_filename,
        "content_type": row.content_type, "file_size": row.file_size,
        "sha256": row.sha256, "notes": row.notes,
        "uploaded_by": row.uploaded_by, "created_at": row.created_at,
    }


def _note_out(row):
    return {
        "id": row.id, "project_id": row.project_id,
        "phase_id": row.phase_id, "body": row.body,
        "is_pinned": bool(row.is_pinned),
        "author_user_id": row.author_user_id,
        "created_at": row.created_at, "updated_at": row.updated_at,
    }


# ---------------------------------------------------------- member picker
#: Roles that may enumerate active company members for project pickers
#: (manager, team, phase/milestone assignees, material-request
#: engineer, approval-policy approver, expense payee, labour entry).
#: This is deliberately narrower than "projects read": scoped
#: engineers/employees, warehouse, board and auditor roles keep the
#: manual-ID fallback in the UI and cannot enumerate the directory.
MEMBER_PICKER_ROLES = PROJECT_MANAGE_ROLES + (
    "finance_manager", "accounts_manager", "procurement_manager",
)


@router.get("/member-picker")
def member_picker(company_id: str,
                  q: str | None = Query(default=None, max_length=120),
                  limit: int = Query(default=200, ge=1, le=500),
                  user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    """Purpose-limited member picker for project screens.

    Tenant-scoped to ``company_id`` and gated by the central
    ``projects`` read matrix plus MEMBER_PICKER_ROLES. Returns only
    the minimal fields a picker needs (membership/user id, display
    name, company role, department) for *active* members — never
    email, invite, salary or any HR/finance data. The general member
    directory endpoint keeps its stricter admin/HR gating.
    """
    membership = _access(db, company_id, user, "read")
    if membership.role not in MEMBER_PICKER_ROLES:
        raise HTTPException(
            403, "Member picker is restricted to project management, "
                 "finance, accounts and procurement manager roles")
    stmt = (
        select(CompanyMembership, User)
        .join(User, User.id == CompanyMembership.user_id)
        .where(CompanyMembership.company_id == company_id,
               CompanyMembership.is_active.is_(True))
    )
    if q and q.strip():
        stmt = stmt.where(User.full_name.ilike(f"%{q.strip()}%"))
    rows = db.execute(
        stmt.order_by(User.full_name, CompanyMembership.id)
        .limit(limit)).all()
    departments = {
        p.membership_id: p.department
        for p in db.scalars(select(EmployeeProfile).where(
            EmployeeProfile.company_id == company_id,
            EmployeeProfile.membership_id.in_(
                [m.id for m, _ in rows] or ["__none__"]))).all()
    }
    return [{
        "membership_id": member.id,
        "user_id": member.user_id,
        "name": person.full_name,
        "company_role": member.role,
        "department": departments.get(member.id),
    } for member, person in rows]


# ------------------------------------------------------- employee -> projects
@router.get("/my-assignments")
def my_assignments(company_id: str,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    rows = db.scalars(select(ProjectTeamAssignment).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.user_id == user.id)
        .order_by(ProjectTeamAssignment.is_active.desc(),
                  ProjectTeamAssignment.created_at)).all()
    managed = db.scalars(select(Project).where(
        Project.company_id == company_id,
        Project.manager_user_id == user.id)
        .order_by(Project.project_code)).all()
    projects = {
        p.id: p for p in db.scalars(select(Project).where(
            Project.company_id == company_id,
            Project.id.in_([r.project_id for r in rows] or ["__none__"])))
        .all()}
    return {
        "membership_id": membership.id,
        "assignments": [{
            **_team_out(db, r),
            "project_code": projects[r.project_id].project_code
            if r.project_id in projects else None,
            "project_name": projects[r.project_id].name
            if r.project_id in projects else None,
            "project_status": projects[r.project_id].status
            if r.project_id in projects else None,
        } for r in rows],
        "managed_projects": [_project_out(db, p) for p in managed],
        "active_allocation_percent": _s(sum(
            (_d(r.allocation_percent) for r in rows if r.is_active),
            Decimal(0))),
    }


@router.get("/employees/{membership_id}/projects")
def employee_projects(company_id: str, membership_id: str,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    membership = _access(db, company_id, user, "read")
    if membership_id != membership.id and \
            membership.role not in PROJECT_MANAGE_ROLES:
        raise HTTPException(
            403, "Only project management roles may view another "
                 "employee's project assignments")
    target = db.scalar(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.id == membership_id))
    if target is None:
        raise HTTPException(404, "Employee not found in this company")
    rows = db.scalars(select(ProjectTeamAssignment).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.membership_id == membership_id)
        .order_by(ProjectTeamAssignment.is_active.desc(),
                  ProjectTeamAssignment.created_at)).all()
    result = []
    for row in rows:
        project = db.scalar(select(Project).where(
            Project.company_id == company_id,
            Project.id == row.project_id))
        if project is None:
            continue
        # A project manager sees only the intersection with own scope.
        if membership.role in SCOPED_ROLES and \
                project.manager_user_id != user.id and \
                not _is_assigned(db, company_id, project.id, user.id):
            continue
        result.append({
            **_team_out(db, row),
            "project_code": project.project_code,
            "project_name": project.name,
            "project_status": project.status,
        })
    managed = db.scalars(select(Project).where(
        Project.company_id == company_id,
        Project.manager_user_id == target.user_id)
        .order_by(Project.project_code)).all()
    if membership.role in SCOPED_ROLES:
        managed = [p for p in managed
                   if p.manager_user_id == user.id
                   or _is_assigned(db, company_id, p.id, user.id)]
    return {
        "employee": _member_info(
            db, company_id, [membership_id]).get(membership_id),
        "assignments": result,
        "managed_projects": [_project_out(db, p) for p in managed],
        "active_allocation_percent": _s(sum(
            (_d(r.allocation_percent) for r in rows if r.is_active),
            Decimal(0))),
    }


# ---------------------------------------------------------------------- team
@router.get("/{project_id}/team")
def list_team(company_id: str, project_id: str,
              include_inactive: bool = True,
              user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    _read_project(db, company_id, project_id, user)
    stmt = select(ProjectTeamAssignment).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.project_id == project_id)
    if not include_inactive:
        stmt = stmt.where(ProjectTeamAssignment.is_active.is_(True))
    rows = db.scalars(stmt.order_by(
        ProjectTeamAssignment.is_active.desc(),
        ProjectTeamAssignment.created_at)).all()
    return [_team_out(db, r) for r in rows]


@router.post("/{project_id}/team", status_code=201)
def assign_team_member(company_id: str, project_id: str,
                       payload: TeamAssignCreate,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership, project = _manage_project(db, company_id, project_id, user)
    member = _member(db, company_id, payload.membership_id)
    _check_dates(payload.start_date, payload.end_date, "Assignment ")
    duplicate = db.scalar(select(ProjectTeamAssignment.id).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.project_id == project_id,
        ProjectTeamAssignment.membership_id == member.id,
        ProjectTeamAssignment.role_on_project == payload.role_on_project,
        ProjectTeamAssignment.is_active.is_(True)).limit(1))
    if duplicate:
        raise HTTPException(
            422, "Member already holds this active role on the project")
    _check_allocation(db, company_id, member.id,
                      payload.allocation_percent, payload.start_date,
                      payload.end_date)
    row = ProjectTeamAssignment(
        company_id=company_id, project_id=project_id,
        membership_id=member.id, user_id=member.user_id,
        role_on_project=payload.role_on_project,
        responsibilities=payload.responsibilities,
        allocation_percent=payload.allocation_percent,
        start_date=payload.start_date, end_date=payload.end_date,
        assigned_by=user.id)
    db.add(row)
    db.flush()
    _event(db, company_id, project, membership, user,
           "project_team_assigned",
           f"Member assigned as {payload.role_on_project} "
           f"({_s(payload.allocation_percent)}%)",
           details={"membership_id": member.id,
                    "role_on_project": payload.role_on_project})
    if member.user_id != user.id:
        notify(db, company_id=company_id, user_id=member.user_id,
               type="project_team_assigned",
               title=f"Assigned to project {project.project_code}",
               body=f"Role: {payload.role_on_project}",
               entity_type="project", entity_id=project.id,
               dedupe_key=f"project:{project.id}:team:{row.id}")
    _commit(db, "Team assignment conflict")
    db.refresh(row)
    return _team_out(db, row)


@router.patch("/{project_id}/team/{assignment_id}")
def update_team_member(company_id: str, project_id: str,
                       assignment_id: str, payload: TeamAssignUpdate,
                       user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    membership, project = _manage_project(db, company_id, project_id, user)
    row = db.scalar(select(ProjectTeamAssignment).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.project_id == project_id,
        ProjectTeamAssignment.id == assignment_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Team assignment not found")
    fields = payload.model_fields_set
    for field in ("role_on_project", "responsibilities",
                  "allocation_percent", "start_date", "end_date",
                  "is_active"):
        if field in fields:
            value = getattr(payload, field)
            if field in ("allocation_percent", "is_active") \
                    and value is None:
                raise HTTPException(422, f"{field} cannot be null")
            setattr(row, field, value)
    if row.is_active is False and row.end_date is None:
        row.end_date = date.today()
    _check_dates(row.start_date, row.end_date, "Assignment ")
    if row.is_active:
        _check_allocation(db, company_id, row.membership_id,
                          row.allocation_percent, row.start_date,
                          row.end_date, exclude_id=row.id)
    _event(db, company_id, project, membership, user,
           "project_team_updated",
           f"Team assignment updated ({', '.join(sorted(fields))})",
           details={"assignment_id": row.id, "fields": sorted(fields),
                    "is_active": bool(row.is_active)})
    _commit(db, "Team assignment conflict")
    db.refresh(row)
    return _team_out(db, row)


@router.delete("/{project_id}/team/{assignment_id}")
def end_team_assignment(company_id: str, project_id: str,
                        assignment_id: str,
                        user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    """End (deactivate) an assignment; history is preserved."""
    membership, project = _manage_project(db, company_id, project_id, user)
    row = db.scalar(select(ProjectTeamAssignment).where(
        ProjectTeamAssignment.company_id == company_id,
        ProjectTeamAssignment.project_id == project_id,
        ProjectTeamAssignment.id == assignment_id).with_for_update())
    if row is None:
        raise HTTPException(404, "Team assignment not found")
    row.is_active = False
    if row.end_date is None:
        row.end_date = date.today()
    _event(db, company_id, project, membership, user,
           "project_team_ended", "Team assignment ended",
           details={"assignment_id": row.id})
    _commit(db, "Team assignment conflict")
    db.refresh(row)
    return _team_out(db, row)


# -------------------------------------------------------------------- phases
def _check_phase_totals(db, company_id, project, budget, weight,
                        exclude_id=None):
    rows = db.scalars(select(ProjectPhase).where(
        ProjectPhase.company_id == company_id,
        ProjectPhase.project_id == project.id,
        ProjectPhase.status != "cancelled")).all()
    budget_total = _d(budget) + sum(
        (_d(r.budget_amount) for r in rows if r.id != exclude_id),
        Decimal(0))
    if _d(project.approved_budget) > 0 and \
            budget_total > _d(project.approved_budget):
        raise HTTPException(
            422, "Phase budgets total "
                 f"{_s(budget_total)} exceeds approved budget "
                 f"{_s(project.approved_budget)} {project.currency}")
    weight_total = _d(weight) + sum(
        (_d(r.weight_percent) for r in rows if r.id != exclude_id),
        Decimal(0))
    if weight_total > 100:
        raise HTTPException(
            422, f"Phase weights total {_s(weight_total)}% "
                 "(maximum 100%)")


def _check_phase_status(db, company_id, phase):
    if phase.status == "completed" and _d(phase.progress_percent) < 100:
        raise HTTPException(
            422, "Completing a phase requires progress_percent = 100")
    if phase.status in ("in_progress", "completed") \
            and phase.predecessor_phase_id:
        predecessor = db.get(ProjectPhase, phase.predecessor_phase_id)
        if predecessor is None or predecessor.company_id != company_id \
                or predecessor.status != "completed":
            raise HTTPException(
                422, "Predecessor phase must be completed before this "
                     "phase can start")
    if phase.status == "in_progress" and phase.actual_start_date is None:
        phase.actual_start_date = date.today()
    if phase.status == "completed" and phase.actual_end_date is None:
        phase.actual_end_date = date.today()


@router.get("/{project_id}/phases")
def list_phases(company_id: str, project_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    _read_project(db, company_id, project_id, user)
    rows = db.scalars(select(ProjectPhase).where(
        ProjectPhase.company_id == company_id,
        ProjectPhase.project_id == project_id)
        .order_by(ProjectPhase.sequence, ProjectPhase.code)).all()
    return [_phase_out(db, r) for r in rows]


@router.post("/{project_id}/phases", status_code=201)
def create_phase(company_id: str, project_id: str, payload: PhaseCreate,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership, project = _manage_project(db, company_id, project_id, user)
    _check_dates(payload.planned_start_date, payload.planned_end_date,
                 "Phase planned ")
    if payload.predecessor_phase_id:
        _phase(db, company_id, project_id, payload.predecessor_phase_id)
    if payload.lead_membership_id:
        _member(db, company_id, payload.lead_membership_id)
    assignees = _members(db, company_id, payload.assignee_membership_ids)
    _check_phase_totals(db, company_id, project, payload.budget_amount,
                        payload.weight_percent)
    row = ProjectPhase(
        company_id=company_id, project_id=project_id,
        code=payload.code.strip().upper(), name=payload.name.strip(),
        description=payload.description, sequence=payload.sequence,
        status=payload.status,
        planned_start_date=payload.planned_start_date,
        planned_end_date=payload.planned_end_date,
        budget_amount=payload.budget_amount,
        progress_percent=payload.progress_percent,
        weight_percent=payload.weight_percent,
        predecessor_phase_id=payload.predecessor_phase_id,
        lag_days=payload.lag_days,
        lead_membership_id=payload.lead_membership_id,
        created_by=user.id)
    _check_phase_status(db, company_id, row)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Phase code already exists on this project")
    _replace_assignees(db, company_id, ProjectPhaseAssignee, "phase_id",
                       row.id, assignees, "role_on_phase")
    _event(db, company_id, project, membership, user,
           "project_phase_created", f"Phase {row.code} created",
           details={"phase_id": row.id, "code": row.code})
    _commit(db, "Phase code already exists on this project")
    db.refresh(row)
    return _phase_out(db, row)


@router.patch("/{project_id}/phases/{phase_id}")
def update_phase(company_id: str, project_id: str, phase_id: str,
                 payload: PhaseUpdate,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership, project = _read_project(db, company_id, project_id, user)
    row = _phase(db, company_id, project_id, phase_id, lock=True)
    fields = payload.model_fields_set
    is_manager = membership.role in PROJECT_MANAGE_ROLES
    if not is_manager:
        is_assignee = row.lead_membership_id == membership.id or \
            db.scalar(select(ProjectPhaseAssignee.id).where(
                ProjectPhaseAssignee.company_id == company_id,
                ProjectPhaseAssignee.phase_id == phase_id,
                ProjectPhaseAssignee.membership_id == membership.id)
                .limit(1)) is not None
        if not is_assignee or not fields <= {"progress_percent", "status"}:
            raise HTTPException(
                403, "Only phase assignees may report phase progress; "
                     "structure/budget changes need a project manager")
        if payload.status not in (None, "in_progress", "on_hold",
                                  "completed"):
            raise HTTPException(
                403, "Assignees may only start, hold or complete a phase")
    if project.status in ("completed", "cancelled", "archived"):
        raise HTTPException(
            422, f"A {project.status} project is read-only")
    if "predecessor_phase_id" in fields and payload.predecessor_phase_id:
        _phase(db, company_id, project_id, payload.predecessor_phase_id)
        _check_cycle(db, company_id, ProjectPhase, phase_id,
                     payload.predecessor_phase_id, "phase")
    if "lead_membership_id" in fields and payload.lead_membership_id:
        _member(db, company_id, payload.lead_membership_id)
    assignees = None
    if "assignee_membership_ids" in fields:
        assignees = _members(db, company_id,
                             payload.assignee_membership_ids or [])
    for field in (
        "code", "name", "description", "sequence", "status",
        "planned_start_date", "planned_end_date", "actual_start_date",
        "actual_end_date", "budget_amount", "progress_percent",
        "weight_percent", "predecessor_phase_id", "lag_days",
        "lead_membership_id",
    ):
        if field in fields:
            value = getattr(payload, field)
            if field in ("code", "name"):
                value = (value or "").strip()
                if field == "code":
                    value = value.upper()
                if not value:
                    raise HTTPException(422, f"{field} cannot be empty")
            if field in ("sequence", "status", "budget_amount",
                         "progress_percent", "weight_percent",
                         "lag_days") and value is None:
                raise HTTPException(422, f"{field} cannot be null")
            setattr(row, field, value)
    _check_dates(row.planned_start_date, row.planned_end_date,
                 "Phase planned ")
    _check_dates(row.actual_start_date, row.actual_end_date,
                 "Phase actual ")
    _check_phase_totals(db, company_id, project, row.budget_amount,
                        row.weight_percent, exclude_id=row.id)
    _check_phase_status(db, company_id, row)
    if assignees is not None:
        _replace_assignees(db, company_id, ProjectPhaseAssignee,
                           "phase_id", row.id, assignees, "role_on_phase")
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Phase code already exists on this project")
    _event(db, company_id, project, membership, user,
           "project_phase_updated",
           f"Phase {row.code} updated ({', '.join(sorted(fields))})",
           details={"phase_id": row.id, "fields": sorted(fields),
                    "status": row.status,
                    "progress_percent": _s(row.progress_percent)})
    _commit(db, "Phase code already exists on this project")
    db.refresh(row)
    return _phase_out(db, row)


@router.delete("/{project_id}/phases/{phase_id}")
def delete_phase(company_id: str, project_id: str, phase_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    membership, project = _manage_project(db, company_id, project_id, user)
    row = _phase(db, company_id, project_id, phase_id, lock=True)
    linked = (
        db.scalar(select(ProjectPhase.id).where(
            ProjectPhase.company_id == company_id,
            ProjectPhase.predecessor_phase_id == phase_id).limit(1))
        or db.scalar(select(ProjectMilestone.id).where(
            ProjectMilestone.company_id == company_id,
            ProjectMilestone.phase_id == phase_id).limit(1))
        or db.scalar(select(ProjectDocument.id).where(
            ProjectDocument.company_id == company_id,
            ProjectDocument.phase_id == phase_id).limit(1))
        or db.scalar(select(ProjectNote.id).where(
            ProjectNote.company_id == company_id,
            ProjectNote.phase_id == phase_id).limit(1)))
    if linked:
        raise HTTPException(
            409, "Phase is referenced by other records and cannot be "
                 "deleted; cancel it instead")
    code = row.code
    _event(db, company_id, project, membership, user,
           "project_phase_deleted", f"Phase {code} deleted",
           details={"phase_id": phase_id, "code": code})
    db.delete(row)
    _commit(db, "Phase delete conflict")
    return {"deleted": True, "code": code}


# ---------------------------------------------------------------- milestones
def _check_milestone_status(db, company_id, row, user):
    if row.status == "achieved":
        if row.predecessor_milestone_id:
            predecessor = db.get(ProjectMilestone,
                                 row.predecessor_milestone_id)
            if predecessor is None \
                    or predecessor.company_id != company_id \
                    or predecessor.status != "achieved":
                raise HTTPException(
                    422, "Predecessor milestone must be achieved first")
        row.progress_percent = Decimal("100")
        if row.achieved_at is None:
            row.achieved_at = datetime.now(timezone.utc)
            row.achieved_by = user.id
    elif row.status in ("pending", "missed", "cancelled"):
        row.achieved_at = None
        row.achieved_by = None


@router.get("/{project_id}/milestones")
def list_milestones(company_id: str, project_id: str,
                    phase_id: str | None = None,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _read_project(db, company_id, project_id, user)
    stmt = select(ProjectMilestone).where(
        ProjectMilestone.company_id == company_id,
        ProjectMilestone.project_id == project_id)
    if phase_id:
        stmt = stmt.where(ProjectMilestone.phase_id == phase_id)
    rows = db.scalars(stmt.order_by(
        ProjectMilestone.due_date, ProjectMilestone.created_at)).all()
    return [_milestone_out(db, r) for r in rows]


@router.post("/{project_id}/milestones", status_code=201)
def create_milestone(company_id: str, project_id: str,
                     payload: MilestoneCreate,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership, project = _manage_project(db, company_id, project_id, user)
    if payload.phase_id:
        _phase(db, company_id, project_id, payload.phase_id)
    if payload.predecessor_milestone_id:
        _milestone(db, company_id, project_id,
                   payload.predecessor_milestone_id)
    assignees = _members(db, company_id, payload.assignee_membership_ids)
    row = ProjectMilestone(
        company_id=company_id, project_id=project_id,
        phase_id=payload.phase_id, name=payload.name.strip(),
        description=payload.description, due_date=payload.due_date,
        status=payload.status, budget_amount=payload.budget_amount,
        progress_percent=payload.progress_percent,
        predecessor_milestone_id=payload.predecessor_milestone_id,
        created_by=user.id)
    _check_milestone_status(db, company_id, row, user)
    db.add(row)
    db.flush()
    _replace_assignees(db, company_id, ProjectMilestoneAssignee,
                       "milestone_id", row.id, assignees,
                       "role_on_milestone")
    _event(db, company_id, project, membership, user,
           "project_milestone_created",
           f"Milestone '{row.name}' created",
           details={"milestone_id": row.id})
    _commit(db, "Milestone conflict")
    db.refresh(row)
    return _milestone_out(db, row)


@router.patch("/{project_id}/milestones/{milestone_id}")
def update_milestone(company_id: str, project_id: str, milestone_id: str,
                     payload: MilestoneUpdate,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership, project = _read_project(db, company_id, project_id, user)
    row = _milestone(db, company_id, project_id, milestone_id, lock=True)
    fields = payload.model_fields_set
    if membership.role not in PROJECT_MANAGE_ROLES:
        is_assignee = db.scalar(
            select(ProjectMilestoneAssignee.id).where(
                ProjectMilestoneAssignee.company_id == company_id,
                ProjectMilestoneAssignee.milestone_id == milestone_id,
                ProjectMilestoneAssignee.membership_id == membership.id)
            .limit(1)) is not None
        if not is_assignee or not fields <= {"progress_percent", "status"}:
            raise HTTPException(
                403, "Only milestone assignees may report milestone "
                     "progress; other changes need a project manager")
        if payload.status not in (None, "pending", "achieved", "missed"):
            raise HTTPException(
                403, "Assignees may not cancel a milestone")
    if project.status in ("completed", "cancelled", "archived"):
        raise HTTPException(
            422, f"A {project.status} project is read-only")
    if "phase_id" in fields and payload.phase_id:
        _phase(db, company_id, project_id, payload.phase_id)
    if "predecessor_milestone_id" in fields \
            and payload.predecessor_milestone_id:
        _milestone(db, company_id, project_id,
                   payload.predecessor_milestone_id)
        _check_cycle(db, company_id, ProjectMilestone, milestone_id,
                     payload.predecessor_milestone_id, "milestone")
    assignees = None
    if "assignee_membership_ids" in fields:
        assignees = _members(db, company_id,
                             payload.assignee_membership_ids or [])
    for field in (
        "name", "description", "phase_id", "due_date", "status",
        "budget_amount", "progress_percent", "predecessor_milestone_id",
    ):
        if field in fields:
            value = getattr(payload, field)
            if field == "name":
                value = (value or "").strip()
                if not value:
                    raise HTTPException(422, "name cannot be empty")
            if field in ("status", "budget_amount",
                         "progress_percent") and value is None:
                raise HTTPException(422, f"{field} cannot be null")
            setattr(row, field, value)
    _check_milestone_status(db, company_id, row, user)
    if assignees is not None:
        _replace_assignees(db, company_id, ProjectMilestoneAssignee,
                           "milestone_id", row.id, assignees,
                           "role_on_milestone")
    _event(db, company_id, project, membership, user,
           "project_milestone_updated",
           f"Milestone '{row.name}' updated "
           f"({', '.join(sorted(fields))})",
           details={"milestone_id": row.id, "fields": sorted(fields),
                    "status": row.status})
    if "status" in fields and row.status in ("achieved", "missed"):
        _notify_project(
            db, company_id, project, type="project_milestone",
            title=f"Milestone {row.status} on {project.project_code}",
            body=row.name,
            dedupe_suffix=f"milestone:{row.id}:{row.status}",
            exclude_user_id=user.id)
    _commit(db, "Milestone conflict")
    db.refresh(row)
    return _milestone_out(db, row)


@router.delete("/{project_id}/milestones/{milestone_id}")
def delete_milestone(company_id: str, project_id: str, milestone_id: str,
                     user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    membership, project = _manage_project(db, company_id, project_id, user)
    row = _milestone(db, company_id, project_id, milestone_id, lock=True)
    if db.scalar(select(ProjectMilestone.id).where(
            ProjectMilestone.company_id == company_id,
            ProjectMilestone.predecessor_milestone_id == milestone_id)
            .limit(1)):
        raise HTTPException(
            409, "Milestone is a predecessor of another milestone; "
                 "cancel it instead")
    name = row.name
    _event(db, company_id, project, membership, user,
           "project_milestone_deleted", f"Milestone '{name}' deleted",
           details={"milestone_id": milestone_id})
    db.delete(row)
    _commit(db, "Milestone delete conflict")
    return {"deleted": True, "name": name}


@router.get("/{project_id}/plan")
def project_plan(company_id: str, project_id: str,
                 user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _membership, project = _read_project(db, company_id, project_id, user)
    _no_financials = _membership.role in NO_FINANCIALS_ROLES
    phases = db.scalars(select(ProjectPhase).where(
        ProjectPhase.company_id == company_id,
        ProjectPhase.project_id == project_id)
        .order_by(ProjectPhase.sequence, ProjectPhase.code)).all()
    milestones = db.scalars(select(ProjectMilestone).where(
        ProjectMilestone.company_id == company_id,
        ProjectMilestone.project_id == project_id)
        .order_by(ProjectMilestone.due_date,
                  ProjectMilestone.created_at)).all()
    active = [p for p in phases if p.status != "cancelled"]
    weight_total = sum((_d(p.weight_percent) for p in active), Decimal(0))
    weighted = None
    if weight_total > 0:
        weighted = _s(sum(
            (_d(p.weight_percent) * _d(p.progress_percent)
             for p in active), Decimal(0)) / weight_total)
    budget_total = sum((_d(p.budget_amount) for p in active), Decimal(0))
    return {
        "project": _project_out(db, project),
        "phases": [_phase_out(db, p) for p in phases],
        "milestones": [_milestone_out(db, m) for m in milestones],
        "weighted_progress_percent": weighted,
        "phase_weight_total_percent": _s(weight_total),
        "phase_budget_total": (None if _no_financials
                               else _s(budget_total)),
        "approved_budget": (None if _no_financials
                            else _s(project.approved_budget)),
        "financials_restricted": _no_financials,
        "currency": project.currency,
    }


# ----------------------------------------------------------------- documents
@router.get("/{project_id}/documents")
def list_documents(company_id: str, project_id: str,
                   user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    _read_project(db, company_id, project_id, user)
    rows = db.scalars(select(ProjectDocument).where(
        ProjectDocument.company_id == company_id,
        ProjectDocument.project_id == project_id)
        .order_by(ProjectDocument.created_at.desc())).all()
    return [_document_out(r) for r in rows]


@router.post("/{project_id}/documents", status_code=201)
async def upload_document(
    company_id: str, project_id: str,
    title: str = Form(min_length=1, max_length=250),
    document_type: str = Form(default="other", max_length=30),
    version: str | None = Form(default=None, max_length=40),
    phase_id: str | None = Form(default=None, max_length=36),
    notes: str | None = Form(default=None, max_length=2000),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    membership, project = _contribute_project(
        db, company_id, project_id, user)
    if document_type not in DOCUMENT_TYPES:
        raise HTTPException(
            422, "document_type must be one of "
                 + ", ".join(DOCUMENT_TYPES))
    if not title.strip():
        raise HTTPException(422, "title cannot be empty")
    if phase_id:
        _phase(db, company_id, project_id, phase_id)
    payload = await file.read(MAX_DOCUMENT_BYTES + 1)
    if not payload:
        raise HTTPException(422, "Uploaded file is empty")
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise HTTPException(
            413, f"Document exceeds {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB")
    row = ProjectDocument(
        company_id=company_id, project_id=project_id, phase_id=phase_id,
        title=title.strip(), document_type=document_type,
        version=version,
        original_filename=(file.filename or "document")[:250],
        content_type=(file.content_type or "application/octet-stream")[:120],
        file_size=len(payload), sha256=sha256(payload).hexdigest(),
        file_data=payload, notes=notes, uploaded_by=user.id)
    db.add(row)
    db.flush()
    _event(db, company_id, project, membership, user,
           "project_document_uploaded",
           f"Document '{row.title}' uploaded ({document_type})",
           details={"document_id": row.id, "sha256": row.sha256,
                    "file_size": row.file_size})
    _commit(db, "Document conflict")
    db.refresh(row)
    return _document_out(row)


@router.get("/{project_id}/documents/{document_id}/download")
def download_document(company_id: str, project_id: str, document_id: str,
                      user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    _read_project(db, company_id, project_id, user)
    row = db.scalar(select(ProjectDocument).where(
        ProjectDocument.company_id == company_id,
        ProjectDocument.project_id == project_id,
        ProjectDocument.id == document_id))
    if row is None:
        raise HTTPException(404, "Document not found")
    filename = row.original_filename.replace('"', "").replace(
        "\r", "").replace("\n", "") or "document"
    return Response(
        content=row.file_data, media_type=row.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-SHA256": row.sha256,
        })


@router.delete("/{project_id}/documents/{document_id}")
def delete_document(company_id: str, project_id: str, document_id: str,
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    membership, project = _read_project(db, company_id, project_id, user)
    row = db.scalar(select(ProjectDocument).where(
        ProjectDocument.company_id == company_id,
        ProjectDocument.project_id == project_id,
        ProjectDocument.id == document_id))
    if row is None:
        raise HTTPException(404, "Document not found")
    if membership.role not in PROJECT_MANAGE_ROLES \
            and row.uploaded_by != user.id:
        raise HTTPException(
            403, "Only the uploader or a project manager may delete "
                 "this document")
    title = row.title
    _event(db, company_id, project, membership, user,
           "project_document_deleted", f"Document '{title}' deleted",
           details={"document_id": document_id, "sha256": row.sha256})
    db.delete(row)
    _commit(db, "Document delete conflict")
    return {"deleted": True, "title": title}


# --------------------------------------------------------------------- notes
@router.get("/{project_id}/notes")
def list_notes(company_id: str, project_id: str,
               user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    _read_project(db, company_id, project_id, user)
    rows = db.scalars(select(ProjectNote).where(
        ProjectNote.company_id == company_id,
        ProjectNote.project_id == project_id)
        .order_by(ProjectNote.is_pinned.desc(),
                  ProjectNote.created_at.desc())).all()
    return [_note_out(r) for r in rows]


@router.post("/{project_id}/notes", status_code=201)
def create_note(company_id: str, project_id: str, payload: NoteCreate,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership, project = _contribute_project(
        db, company_id, project_id, user)
    if not payload.body.strip():
        raise HTTPException(422, "body cannot be empty")
    if payload.phase_id:
        _phase(db, company_id, project_id, payload.phase_id)
    row = ProjectNote(
        company_id=company_id, project_id=project_id,
        phase_id=payload.phase_id, body=payload.body.strip(),
        is_pinned=payload.is_pinned, author_user_id=user.id)
    db.add(row)
    db.flush()
    _event(db, company_id, project, membership, user,
           "project_note_added", "Project note added",
           details={"note_id": row.id, "phase_id": payload.phase_id})
    _commit(db, "Note conflict")
    db.refresh(row)
    return _note_out(row)


def _note(db, company_id, project_id, note_id):
    row = db.scalar(select(ProjectNote).where(
        ProjectNote.company_id == company_id,
        ProjectNote.project_id == project_id,
        ProjectNote.id == note_id))
    if row is None:
        raise HTTPException(404, "Note not found")
    return row


@router.patch("/{project_id}/notes/{note_id}")
def update_note(company_id: str, project_id: str, note_id: str,
                payload: NoteUpdate,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership, project = _read_project(db, company_id, project_id, user)
    row = _note(db, company_id, project_id, note_id)
    if membership.role not in PROJECT_MANAGE_ROLES \
            and row.author_user_id != user.id:
        raise HTTPException(
            403, "Only the author or a project manager may edit "
                 "this note")
    if "body" in payload.model_fields_set:
        row.body = (payload.body or "").strip()
        if not row.body:
            raise HTTPException(422, "body cannot be empty")
    if "is_pinned" in payload.model_fields_set \
            and payload.is_pinned is not None:
        row.is_pinned = payload.is_pinned
    _event(db, company_id, project, membership, user,
           "project_note_updated", "Project note updated",
           details={"note_id": row.id})
    _commit(db, "Note conflict")
    db.refresh(row)
    return _note_out(row)


@router.delete("/{project_id}/notes/{note_id}")
def delete_note(company_id: str, project_id: str, note_id: str,
                user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    membership, project = _read_project(db, company_id, project_id, user)
    row = _note(db, company_id, project_id, note_id)
    if membership.role not in PROJECT_MANAGE_ROLES \
            and row.author_user_id != user.id:
        raise HTTPException(
            403, "Only the author or a project manager may delete "
                 "this note")
    _event(db, company_id, project, membership, user,
           "project_note_deleted", "Project note deleted",
           details={"note_id": note_id})
    db.delete(row)
    _commit(db, "Note delete conflict")
    return {"deleted": True}


# ------------------------------------------------------------------- history
@router.get("/{project_id}/history")
def project_history(company_id: str, project_id: str,
                    limit: int = Query(default=200, ge=1, le=500),
                    user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    _read_project(db, company_id, project_id, user)
    rows = db.scalars(select(ProjectEvent).where(
        ProjectEvent.company_id == company_id,
        ProjectEvent.project_id == project_id)
        .order_by(ProjectEvent.created_at.desc(),
                  ProjectEvent.id.desc()).limit(limit)).all()
    return [{
        "id": r.id, "event_type": r.event_type, "summary": r.summary,
        "from_status": r.from_status, "to_status": r.to_status,
        "details": r.details, "actor_user_id": r.actor_user_id,
        "actor_role": r.actor_role, "created_at": r.created_at,
    } for r in rows]
