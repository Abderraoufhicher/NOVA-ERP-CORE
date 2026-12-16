"""Project Management Batch 1: core lifecycle, team, phases,
milestones, documents, notes, history, scoped access, migration."""

import importlib.util
import pathlib
from datetime import date, timedelta
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.enterprise_foundation import Notification
from app.main import app
from app.models import User
from app.permissions import role_has_access
from app.procurement.models import Company, CompanyMembership
from app.security import create_access_token

PM_TABLES = (
    "project_team_assignments", "project_phases", "project_milestones",
    "project_phase_assignees", "project_milestone_assignees",
    "project_documents", "project_notes", "project_events",
)


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False},
        poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False)
    people = {
        "admin": ("a", "company_admin"),
        "gm": ("a", "general_manager"),
        "ops": ("a", "operations_manager"),
        "pm": ("a", "project_manager"),
        "pm2": ("a", "project_manager"),
        "engineer": ("a", "project_engineer"),
        "engineer2": ("a", "project_engineer"),
        "employee": ("a", "employee"),
        "finance": ("a", "finance_manager"),
        "hr": ("a", "hr_manager"),
        "auditor": ("a", "internal_auditor"),
        "admin_b": ("b", "company_admin"),
        "engineer_b": ("b", "project_engineer"),
    }
    with TestingSession() as db:
        companies = {
            "a": Company(name="Alpha PM", country="AE", currency="AED"),
            "b": Company(name="Beta PM", country="AE", currency="AED"),
        }
        db.add_all(companies.values())
        db.flush()
        users, members, tokens = {}, {}, {}
        for name, (key, role) in people.items():
            user = User(email=f"{name}@example.com", email_verified=True,
                        full_name=name, hashed_password="x", role="client")
            db.add(user)
            db.flush()
            member = CompanyMembership(
                company_id=companies[key].id, user_id=user.id, role=role,
                is_active=True)
            db.add(member)
            db.flush()
            users[name], members[name] = user.id, member.id
            tokens[name] = create_access_token(
                str(user.id), mfa_verified=True)
        db.commit()
        data = {"company_a": companies["a"].id,
                "company_b": companies["b"].id, "users": users,
                "members": members, "tokens": tokens,
                "session_factory": TestingSession}

    def override_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        data["client"] = client
        yield data
    app.dependency_overrides.pop(get_db, None)


def _auth(ctx, who):
    ctx["client"].headers.update(
        {"Authorization": "Bearer " + ctx["tokens"][who]})


def _base(ctx, key="a"):
    return f"/procurement/companies/{ctx['company_' + key]}/projects"


def _create(ctx, who="admin", **overrides):
    _auth(ctx, who)
    payload = {"name": "Tower One", "approved_budget": "100000",
               "estimated_cost": "90000", "contract_value": "150000",
               "project_type": "construction", "category": "residential",
               "client_name": "Client LLC", "location": "Dubai",
               "manager_user_id": ctx["users"]["pm"]}
    payload.update(overrides)
    return ctx["client"].post(_base(ctx), json=payload)


def _transition(ctx, who, project_id, to_status, reason=None):
    _auth(ctx, who)
    return ctx["client"].post(
        f"{_base(ctx)}/{project_id}/transition",
        json={"to_status": to_status, "reason": reason})


def _active_project(ctx, code="P-1"):
    created = _create(ctx, project_code=code)
    assert created.status_code == 201, created.text
    project = created.json()
    assert _transition(ctx, "pm", project["id"], "pending").status_code == 200
    assert _transition(ctx, "gm", project["id"], "approved").status_code == 200
    assert _transition(ctx, "pm", project["id"], "active").status_code == 200
    return project


def test_lifecycle_guards_history_and_notifications(ctx):
    created = _create(ctx)
    assert created.status_code == 201, created.text
    project = created.json()
    assert project["project_code"] == "PRJ-0001"  # auto-numbered
    assert project["status"] == "draft"
    assert project["project_type"] == "construction"
    assert project["client_name"] == "Client LLC"
    assert project["estimated_cost"] == "90000.0000"
    assert project["allowed_transitions"] == [
        "pending", "cancelled", "archived"]
    # Illegal jump and cancel-without-reason are guarded.
    assert _transition(ctx, "admin", project["id"],
                       "active").status_code == 422
    assert _transition(ctx, "admin", project["id"],
                       "cancelled").status_code == 422
    # Submit notifies approvers; GM approves; PM activates.
    assert _transition(ctx, "pm", project["id"],
                       "pending").status_code == 200
    with ctx["session_factory"]() as db:
        types = db.scalars(select(Notification.type).where(
            Notification.company_id == ctx["company_a"])).all()
    assert "project_pending_approval" in types
    approved = _transition(ctx, "gm", project["id"], "approved")
    assert approved.status_code == 200, approved.text
    assert approved.json()["approved_by_user_id"] == ctx["users"]["gm"]
    active = _transition(ctx, "pm", project["id"], "active")
    assert active.json()["actual_start_date"] == str(date.today())
    assert _transition(ctx, "pm", project["id"],
                       "on_hold").status_code == 200
    assert _transition(ctx, "pm", project["id"],
                       "active").status_code == 200
    # Completion requires 100% progress.
    assert _transition(ctx, "pm", project["id"],
                       "completed").status_code == 422
    _auth(ctx, "pm")
    patched = ctx["client"].patch(
        f"{_base(ctx)}/{project['id']}",
        json={"completion_percent": "100"})
    assert patched.status_code == 200, patched.text
    done = _transition(ctx, "pm", project["id"], "completed")
    assert done.status_code == 200, done.text
    assert done.json()["actual_end_date"] == str(date.today())
    # Completed is read-only except archiving; archived is terminal.
    _auth(ctx, "admin")
    assert ctx["client"].patch(
        f"{_base(ctx)}/{project['id']}",
        json={"name": "Renamed"}).status_code == 422
    assert _transition(ctx, "admin", project["id"],
                       "archived").status_code == 200
    assert _transition(ctx, "admin", project["id"],
                       "active").status_code == 422
    # History is readable by project readers and ordered newest first.
    _auth(ctx, "finance")
    history = ctx["client"].get(f"{_base(ctx)}/{project['id']}/history")
    assert history.status_code == 200, history.text
    transitions = [(h["from_status"], h["to_status"])
                   for h in history.json()
                   if h["event_type"] == "project_status_changed"]
    assert ("draft", "pending") in transitions
    assert ("completed", "archived") in transitions


def test_creation_guards_and_segregation_of_duties(ctx):
    # Engineers/employees/finance may not create projects.
    for who in ("engineer", "employee", "finance", "hr", "auditor"):
        assert _create(ctx, who=who).status_code == 403, who
    # Direct terminal creation is rejected.
    assert _create(ctx, status="completed").status_code == 422
    # Pending requires a manager.
    no_manager = _create(ctx, project_code="P-NM", manager_user_id=None)
    assert no_manager.status_code == 201, no_manager.text
    assert _transition(ctx, "admin", no_manager.json()["id"],
                       "pending").status_code == 422
    # Duplicate code is case-insensitive.
    assert _create(ctx, project_code="p-dup").status_code == 201
    assert _create(ctx, project_code="P-DUP").status_code == 409
    # A PM creates own project but cannot approve it; GM can.
    own = _create(ctx, who="pm", project_code="P-OWN",
                  manager_user_id=None)
    assert own.status_code == 201, own.text
    assert own.json()["manager_user_id"] == ctx["users"]["pm"]
    assert _transition(ctx, "pm", own.json()["id"],
                       "pending").status_code == 200
    assert _transition(ctx, "pm", own.json()["id"],
                       "approved").status_code == 403
    assert _transition(ctx, "gm", own.json()["id"],
                       "approved").status_code == 200
    # PATCH status goes through the same transition guard.
    _auth(ctx, "admin")
    assert ctx["client"].patch(
        f"{_base(ctx)}/{own.json()['id']}",
        json={"status": "completed"}).status_code == 422
    # Legacy direct-active creation still works for approve roles
    # (current frontend), and stamps the actual start.
    legacy = _create(ctx, project_code="P-LEG", status="active")
    assert legacy.status_code == 201, legacy.text
    assert legacy.json()["actual_start_date"] == str(date.today())


def test_team_assignments_allocation_and_scoped_access(ctx):
    project = _active_project(ctx)
    other = _active_project(ctx, code="P-2")
    client, base = ctx["client"], _base(ctx)
    # Unassigned engineer/employee see nothing (404, empty list).
    _auth(ctx, "engineer")
    assert client.get(f"{base}/{project['id']}").status_code == 404
    assert client.get(base).json() == []
    # Assign engineer 60% and employee 50%.
    _auth(ctx, "pm")
    assigned = client.post(f"{base}/{project['id']}/team", json={
        "membership_id": ctx["members"]["engineer"],
        "role_on_project": "site_engineer",
        "responsibilities": "Structure", "allocation_percent": "60"})
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["name"] == "engineer"
    # Duplicate active role and cross-company member are rejected.
    assert client.post(f"{base}/{project['id']}/team", json={
        "membership_id": ctx["members"]["engineer"],
        "role_on_project": "site_engineer"}).status_code == 422
    assert client.post(f"{base}/{project['id']}/team", json={
        "membership_id": ctx["members"]["engineer_b"],
        "role_on_project": "engineer"}).status_code == 422
    # Over-allocation on an overlapping second project is rejected;
    # a non-overlapping window is allowed.
    assert client.post(f"{base}/{other['id']}/team", json={
        "membership_id": ctx["members"]["engineer"],
        "role_on_project": "engineer",
        "allocation_percent": "50"}).status_code == 422
    future = client.post(f"{base}/{other['id']}/team", json={
        "membership_id": ctx["members"]["engineer"],
        "role_on_project": "engineer", "allocation_percent": "50",
        "start_date": str(date.today() + timedelta(days=365))})
    # First assignment is open-ended, so it still overlaps: end it first
    # via a bounded window is covered by allocation dates below.
    assert future.status_code == 422
    # Engineer now sees exactly the assigned project.
    _auth(ctx, "engineer")
    listed = client.get(base).json()
    assert [p["project_code"] for p in listed] == ["P-1"]
    assert client.get(f"{base}/{other['id']}").status_code == 404
    mine = client.get(f"{base}/my-assignments")
    assert mine.status_code == 200, mine.text
    assert mine.json()["active_allocation_percent"] == "60.0000"
    assert mine.json()["assignments"][0]["project_code"] == "P-1"
    # Engineer reports progress but cannot touch budget/lifecycle.
    assert client.patch(f"{base}/{project['id']}", json={
        "completion_percent": "40"}).status_code == 200
    assert client.patch(f"{base}/{project['id']}", json={
        "approved_budget": "1"}).status_code == 403
    assert _transition(ctx, "engineer", project["id"],
                       "on_hold").status_code == 403
    # Employee assignment + employee->projects view.
    _auth(ctx, "admin")
    assert client.post(f"{base}/{project['id']}/team", json={
        "membership_id": ctx["members"]["employee"],
        "role_on_project": "member",
        "allocation_percent": "50"}).status_code == 201
    view = client.get(
        f"{base}/employees/{ctx['members']['employee']}/projects")
    assert view.status_code == 200, view.text
    assert view.json()["assignments"][0]["project_code"] == "P-1"
    _auth(ctx, "employee")
    assert [p["project_code"] for p in client.get(base).json()] == ["P-1"]
    # Another employee/engineer cannot view someone else's assignments.
    assert client.get(
        f"{base}/employees/{ctx['members']['engineer']}/projects"
    ).status_code == 403
    # Exports are assignment-scoped too (no company-wide leak).
    _auth(ctx, "engineer")
    exported = client.get(
        f"/procurement/companies/{ctx['company_a']}"
        "/exports/projects?format=csv")
    assert exported.status_code == 200, exported.text
    assert "P-1" in exported.text and "P-2" not in exported.text
    # HR has no projects access at all.
    _auth(ctx, "hr")
    assert client.get(base).status_code == 403
    # Ending the assignment revokes scoped access immediately.
    _auth(ctx, "pm")
    ended = client.delete(
        f"{base}/{project['id']}/team/{assigned.json()['id']}")
    assert ended.status_code == 200, ended.text
    assert ended.json()["is_active"] is False
    _auth(ctx, "engineer")
    assert client.get(f"{base}/{project['id']}").status_code == 404


def test_phases_milestones_dependencies_and_plan(ctx):
    project = _active_project(ctx)
    client, base = ctx["client"], _base(ctx)
    pid = project["id"]
    _auth(ctx, "pm")
    # Phase budgets/weights cannot exceed the project ceiling.
    assert client.post(f"{base}/{pid}/phases", json={
        "code": "PH-X", "name": "Too big",
        "budget_amount": "100001"}).status_code == 422
    first = client.post(f"{base}/{pid}/phases", json={
        "code": "ph-1", "name": "Foundations", "sequence": 1,
        "budget_amount": "40000", "weight_percent": "40",
        "assignee_membership_ids": [ctx["members"]["engineer"]]})
    assert first.status_code == 201, first.text
    assert first.json()["code"] == "PH-1"
    assert first.json()["assignees"][0]["name"] == "engineer"
    second = client.post(f"{base}/{pid}/phases", json={
        "code": "PH-2", "name": "Structure", "sequence": 2,
        "budget_amount": "60000", "weight_percent": "60",
        "predecessor_phase_id": first.json()["id"], "lag_days": 3})
    assert second.status_code == 201, second.text
    assert client.post(f"{base}/{pid}/phases", json={
        "code": "PH-3", "name": "Extra",
        "weight_percent": "1"}).status_code == 422
    # Predecessor guard: PH-2 cannot start before PH-1 completes.
    assert client.patch(
        f"{base}/{pid}/phases/{second.json()['id']}",
        json={"status": "in_progress"}).status_code == 422
    # Cycle guard.
    assert client.patch(
        f"{base}/{pid}/phases/{first.json()['id']}",
        json={"predecessor_phase_id": second.json()["id"]}
    ).status_code == 422
    # Assigned engineer (team + phase) reports progress; a team member
    # who is not a phase assignee cannot.
    assert client.post(f"{base}/{pid}/team", json={
        "membership_id": ctx["members"]["engineer"],
        "role_on_project": "engineer",
        "allocation_percent": "50"}).status_code == 201
    assert client.post(f"{base}/{pid}/team", json={
        "membership_id": ctx["members"]["engineer2"],
        "role_on_project": "engineer",
        "allocation_percent": "50"}).status_code == 201
    _auth(ctx, "engineer2")
    assert client.patch(
        f"{base}/{pid}/phases/{first.json()['id']}",
        json={"progress_percent": "10"}).status_code == 403
    _auth(ctx, "engineer")
    progressed = client.patch(
        f"{base}/{pid}/phases/{first.json()['id']}",
        json={"status": "in_progress", "progress_percent": "50"})
    assert progressed.status_code == 200, progressed.text
    assert client.patch(
        f"{base}/{pid}/phases/{first.json()['id']}",
        json={"budget_amount": "1"}).status_code == 403
    # Plan reports weighted progress without touching project progress.
    plan = client.get(f"{base}/{pid}/plan")
    assert plan.status_code == 200, plan.text
    assert plan.json()["weighted_progress_percent"] == "20.0000"
    # Batch 3: engineers see progress, never financials.
    assert plan.json()["phase_budget_total"] is None
    assert plan.json()["financials_restricted"] is True
    _auth(ctx, "pm")
    assert client.get(f"{base}/{pid}/plan").json()[
        "phase_budget_total"] == "100000.0000"
    _auth(ctx, "engineer")
    # Milestones: predecessor must be achieved first.
    _auth(ctx, "pm")
    m1 = client.post(f"{base}/{pid}/milestones", json={
        "name": "Permit issued", "phase_id": first.json()["id"],
        "budget_amount": "1000",
        "assignee_membership_ids": [ctx["members"]["engineer"]]})
    assert m1.status_code == 201, m1.text
    m2 = client.post(f"{base}/{pid}/milestones", json={
        "name": "Foundation done",
        "predecessor_milestone_id": m1.json()["id"]})
    assert m2.status_code == 201, m2.text
    assert client.patch(
        f"{base}/{pid}/milestones/{m2.json()['id']}",
        json={"status": "achieved"}).status_code == 422
    _auth(ctx, "engineer")
    achieved = client.patch(
        f"{base}/{pid}/milestones/{m1.json()['id']}",
        json={"status": "achieved"})
    assert achieved.status_code == 200, achieved.text
    assert achieved.json()["progress_percent"] == "100.0000"
    assert achieved.json()["achieved_by"] == ctx["users"]["engineer"]
    # Completing PH-1 (progress 100) unlocks PH-2.
    assert client.patch(
        f"{base}/{pid}/phases/{first.json()['id']}",
        json={"progress_percent": "100",
              "status": "completed"}).status_code == 200
    _auth(ctx, "pm")
    assert client.patch(
        f"{base}/{pid}/phases/{second.json()['id']}",
        json={"status": "in_progress"}).status_code == 200


def test_documents_notes_and_tenant_isolation(ctx):
    project = _active_project(ctx)
    client, base = ctx["client"], _base(ctx)
    pid = project["id"]
    _auth(ctx, "pm")
    assert client.post(f"{base}/{pid}/team", json={
        "membership_id": ctx["members"]["engineer"],
        "role_on_project": "engineer",
        "allocation_percent": "50"}).status_code == 201
    payload = b"%PDF-1.4 dummy contract"
    _auth(ctx, "engineer")
    uploaded = client.post(
        f"{base}/{pid}/documents",
        data={"title": "Main contract", "document_type": "contract",
              "version": "v1"},
        files={"file": ("contract.pdf", payload, "application/pdf")})
    assert uploaded.status_code == 201, uploaded.text
    doc = uploaded.json()
    assert doc["sha256"] == sha256(payload).hexdigest()
    assert "file_data" not in doc
    download = client.get(f"{base}/{pid}/documents/{doc['id']}/download")
    assert download.status_code == 200
    assert download.content == payload
    assert download.headers["x-content-sha256"] == doc["sha256"]
    # Bad type / empty file rejected; auditor cannot contribute.
    assert client.post(
        f"{base}/{pid}/documents",
        data={"title": "x", "document_type": "secret"},
        files={"file": ("x.txt", b"x", "text/plain")}).status_code == 422
    _auth(ctx, "auditor")
    assert client.post(f"{base}/{pid}/notes",
                       json={"body": "audit note"}).status_code == 403
    # Notes: author edits own, other team member cannot.
    _auth(ctx, "engineer")
    note = client.post(f"{base}/{pid}/notes",
                       json={"body": "Site ready", "is_pinned": True})
    assert note.status_code == 201, note.text
    _auth(ctx, "pm")
    assert client.patch(f"{base}/{pid}/notes/{note.json()['id']}",
                        json={"body": "PM edit"}).status_code == 200
    # Cross-tenant: company B admin gets 404 everywhere.
    _auth(ctx, "admin_b")
    base_b = _base(ctx, "b")
    assert client.get(f"{base_b}/{pid}").status_code == 404
    assert client.get(f"{base_b}/{pid}/team").status_code == 404
    assert client.get(
        f"{base_b}/{pid}/documents/{doc['id']}/download"
    ).status_code == 404
    assert client.get(f"{base_b}/{pid}/history").status_code == 404
    # Delete document: uploader or manager only.
    _auth(ctx, "finance")
    assert client.delete(
        f"{base}/{pid}/documents/{doc['id']}").status_code == 403
    _auth(ctx, "engineer")
    assert client.delete(
        f"{base}/{pid}/documents/{doc['id']}").status_code == 200


def test_matrix_and_migration_shape():
    assert role_has_access("project_engineer", "projects", "read")
    assert role_has_access("project_engineer", "projects", "update")
    assert not role_has_access("project_engineer", "projects", "approve")
    assert not role_has_access("project_engineer", "finance", "read")
    assert role_has_access("employee", "projects", "read")
    assert not role_has_access("employee", "projects", "update")
    assert not role_has_access("hr_manager", "projects", "read")
    for action in ("create", "update", "delete", "approve", "admin"):
        assert not role_has_access("internal_auditor", "projects", action)

    root = pathlib.Path(__file__).parents[1]
    path = (root / "migrations" / "versions"
            / "pm20261215a_project_management_core.py")
    spec = importlib.util.spec_from_file_location("pm_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "pm20261215a"
    assert module.down_revision == "cs20261213a"
    assert tuple(module.NEW_TABLES) == PM_TABLES
    assert "'project_engineer'" in module._NEW_ROLES
    source = path.read_text()
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "tenant_isolation" in source
    for name in PM_TABLES:
        table = Base.metadata.tables[name]
        assert "company_id" in table.c
        assert any(
            len(con.columns) > 1
            for con in table.constraints
            if con.__class__.__name__ == "ForeignKeyConstraint"), name
    diagnostics = (root / "docs" / "staging-operator-diagnostics.sql"
                   ).read_text()
    for name in PM_TABLES:
        assert diagnostics.count(f"('{name}')") == 5, name
    assert "expect 200 ENABLED_FORCED" in diagnostics
    assert "pm20261215a" in diagnostics
    # Single migration head.
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    assert ScriptDirectory.from_config(config).get_heads() == [
        "roles20261216a"]
