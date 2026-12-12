"""Concurrent invitation accept/decline on real PostgreSQL.

SQLite serializes writers, so the row-lock race this guards against
(two transactions both reading invite_status='pending' and both
committing) only reproduces on PostgreSQL. Gated exactly like the
other PostgreSQL integration tests: skipped unless
NOVA_ENABLE_POSTGRES_TESTS=1 with an allowlisted TEST_POSTGRES_URL.
"""
import hashlib
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.db import Base
from app.models import User
from app.procurement.member_schemas import MembershipInviteAction
from app.procurement.members import accept_invite, decline_invite
from app.procurement.models import Company, CompanyMembership
from app.security import hash_password


def _validated_postgres_test_url():
    if os.environ.get("NOVA_ENABLE_POSTGRES_TESTS") != "1":
        return None
    raw_url = os.environ.get("TEST_POSTGRES_URL")
    if not raw_url:
        pytest.fail("PostgreSQL tests enabled but TEST_POSTGRES_URL missing")
    url = make_url(raw_url)
    expected = (
        os.environ.get("NOVA_TEST_POSTGRES_HOST"),
        os.environ.get("NOVA_TEST_POSTGRES_DB"),
        os.environ.get("NOVA_TEST_POSTGRES_USER"),
    )
    if not all(expected):
        pytest.fail("PostgreSQL tests require host/db/user allowlist env")
    if not url.drivername.startswith("postgresql"):
        pytest.fail("TEST_POSTGRES_URL must use PostgreSQL")
    if (url.host, url.database, url.username) != expected:
        pytest.fail("PostgreSQL target does not match the test allowlist")
    if "test" not in (url.database or "").lower():
        pytest.fail("PostgreSQL database name must identify a test database")
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    return url


@pytest.fixture()
def pg_sessions():
    url = _validated_postgres_test_url()
    if url is None:
        pytest.skip("PostgreSQL integration test is not explicitly enabled")
    schema_name = f"nova_test_{uuid4().hex}"
    admin_engine = create_engine(url, poolclass=NullPool)
    with admin_engine.begin() as connection:
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema_name}"')
    # search_path via connection options survives pool resets (the
    # accept path commits then refreshes on a possibly new connection).
    engine = create_engine(
        url, pool_size=5, max_overflow=0,
        connect_args={"options": f"-csearch_path={schema_name}"})

    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield sessions
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(
                f'DROP SCHEMA "{schema_name}" CASCADE')
        admin_engine.dispose()


def _seed_pending_invite(sessions):
    db = sessions()
    invitee = User(email=f"invitee-{uuid4().hex}@test.local",
                   full_name="Invitee",
                   hashed_password=hash_password("InviteePass123!"),
                   email_verified=True, role="client")
    company = Company(name="Concurrency Co")
    db.add_all([invitee, company])
    db.flush()
    token = secrets.token_urlsafe(32)
    membership = CompanyMembership(
        company_id=company.id, user_id=invitee.id,
        role="procurement_user", is_active=False, invite_status="pending",
        invite_token_hash=hashlib.sha256(token.encode()).hexdigest(),
        invite_expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(membership)
    db.commit()
    ids = (company.id, invitee.id, membership.id, token)
    db.close()
    return ids


def _run_concurrently(sessions, company_id, invitee_id, token, actions):
    barrier = threading.Barrier(len(actions))
    outcomes = [None] * len(actions)

    def run(index, action):
        db = sessions()
        try:
            user = db.get(User, invitee_id)
            barrier.wait(timeout=30)
            action(company_id, MembershipInviteAction(token=token), db, user)
            outcomes[index] = 200
        except HTTPException as exc:
            db.rollback()
            outcomes[index] = exc.status_code
        finally:
            db.close()

    threads = [threading.Thread(target=run, args=(i, a))
               for i, a in enumerate(actions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    return outcomes


def test_concurrent_double_accept_exactly_one_wins(pg_sessions):
    company_id, invitee_id, membership_id, token = _seed_pending_invite(
        pg_sessions)
    outcomes = _run_concurrently(
        pg_sessions, company_id, invitee_id, token,
        [accept_invite, accept_invite])
    assert sorted(outcomes) == [200, 403]

    db = pg_sessions()
    membership = db.get(CompanyMembership, membership_id)
    assert membership.invite_status == "accepted"
    assert membership.is_active is True
    assert membership.invite_token_hash is None
    assert db.scalar(select(func.count()).select_from(CompanyMembership)
                     .where(CompanyMembership.user_id == invitee_id)) == 1
    db.close()


def test_concurrent_accept_vs_decline_consistent_outcome(pg_sessions):
    company_id, invitee_id, membership_id, token = _seed_pending_invite(
        pg_sessions)
    outcomes = _run_concurrently(
        pg_sessions, company_id, invitee_id, token,
        [accept_invite, decline_invite])
    assert sorted(outcomes) == [200, 403]

    db = pg_sessions()
    membership = db.get(CompanyMembership, membership_id)
    # Never declined-but-active or accepted-but-inactive.
    assert (membership.invite_status == "accepted") == membership.is_active
    assert membership.invite_status in ("accepted", "declined")
    assert membership.invite_token_hash is None
    db.close()


def _seed_admins_and_target(sessions, *, declined=False):
    db = sessions()
    company = Company(name="Invite Creation Co")
    admins = [
        User(email=f"admin{i}-{uuid4().hex}@test.local",
             full_name=f"Admin {i}",
             hashed_password=hash_password("AdminPass123!"),
             email_verified=True, role="client")
        for i in (1, 2)
    ]
    target = User(email=f"target-{uuid4().hex}@test.local",
                  full_name="Target",
                  hashed_password=hash_password("TargetPass123!"),
                  email_verified=True, role="client")
    db.add_all([company, target, *admins])
    db.flush()
    for admin in admins:
        db.add(CompanyMembership(
            company_id=company.id, user_id=admin.id,
            role="company_admin", is_active=True,
            invite_status="accepted"))
    if declined:
        db.add(CompanyMembership(
            company_id=company.id, user_id=target.id, role="viewer",
            is_active=False, invite_status="declined"))
    db.commit()
    ids = (company.id, [a.id for a in admins], target.id, target.email)
    db.close()
    return ids


def _run_concurrent_invite_creation(sessions, company_id, admin_ids,
                                    target_email):
    from app.procurement.member_schemas import MembershipInvite
    from app.procurement.members import add_registered_employee

    barrier = threading.Barrier(len(admin_ids))
    outcomes = [None] * len(admin_ids)

    def run(index, admin_id):
        db = sessions()
        try:
            admin = db.get(User, admin_id)
            barrier.wait(timeout=30)
            add_registered_employee(
                company_id,
                MembershipInvite(email=target_email,
                                 role="procurement_user"),
                db, admin)
            outcomes[index] = 201
        except HTTPException as exc:
            db.rollback()
            outcomes[index] = exc.status_code
        finally:
            db.close()

    threads = [threading.Thread(target=run, args=(i, a))
               for i, a in enumerate(admin_ids)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    return outcomes


def _assert_single_pending_invite(sessions, company_id, target_id):
    from app.procurement.award_models import MembershipPermissionAudit

    db = sessions()
    rows = db.scalars(select(CompanyMembership).where(
        CompanyMembership.company_id == company_id,
        CompanyMembership.user_id == target_id)).all()
    assert len(rows) == 1
    assert rows[0].invite_status == "pending"
    assert rows[0].is_active is False
    assert rows[0].invite_token_hash
    assert db.scalar(
        select(func.count()).select_from(MembershipPermissionAudit).where(
            MembershipPermissionAudit.company_id == company_id,
            MembershipPermissionAudit.target_user_id == target_id,
            MembershipPermissionAudit.action == "member_invited")) == 1
    db.close()


def test_concurrent_invite_creation_one_201_one_409(pg_sessions):
    company_id, admin_ids, target_id, target_email = \
        _seed_admins_and_target(pg_sessions)
    outcomes = _run_concurrent_invite_creation(
        pg_sessions, company_id, admin_ids, target_email)
    # Never a 500 from the (company_id, user_id) unique constraint.
    assert sorted(outcomes) == [201, 409]
    _assert_single_pending_invite(pg_sessions, company_id, target_id)


def test_concurrent_reinvite_declined_one_201_one_409(pg_sessions):
    company_id, admin_ids, target_id, target_email = \
        _seed_admins_and_target(pg_sessions, declined=True)
    outcomes = _run_concurrent_invite_creation(
        pg_sessions, company_id, admin_ids, target_email)
    assert sorted(outcomes) == [201, 409]
    _assert_single_pending_invite(pg_sessions, company_id, target_id)
