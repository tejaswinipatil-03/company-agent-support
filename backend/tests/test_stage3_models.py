from datetime import datetime, timedelta, timezone
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import ensure_leave_balances, hash_password, seed_first_admin
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import (
    ChatDraft,
    LeaveBalance,
    PendingAction,
    PendingActionStatusEnum,
    PendingActionTypeEnum,
    RoleEnum,
    User,
)

TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def test_db():
    Base.metadata.create_all(bind=TEST_ENGINE)
    db = TestingSessionLocal()
    seed_first_admin(db)
    ensure_leave_balances(db)

    def _override_get_db():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    yield db
    app.dependency_overrides.clear()
    db.close()
    Base.metadata.drop_all(bind=TEST_ENGINE)


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=True)


def test_stage3_tables_created():
    tables = set(inspect(TEST_ENGINE).get_table_names())
    assert {
        "users",
        "documents",
        "document_roles",
        "revoked_tokens",
        "tickets",
        "leave_balances",
        "leave_requests",
        "pending_actions",
        "chat_drafts",
    }.issubset(tables)


def test_leave_balance_backfill_is_idempotent(test_db):
    # Create an existing user with no balance row
    u = User(
        email="legacy@example.com",
        full_name="Legacy User",
        password_hash=hash_password("secret123"),
        role=RoleEnum.employee,
    )
    test_db.add(u)
    test_db.commit()
    test_db.refresh(u)

    created = ensure_leave_balances(test_db)
    assert created == 1

    bal = test_db.query(LeaveBalance).filter(LeaveBalance.user_id == u.id).first()
    assert bal is not None
    assert bal.annual_days_remaining == settings.default_leave_balance

    # Adjust balance and verify backfill does not overwrite or duplicate
    bal.annual_days_remaining = 12
    test_db.commit()
    assert ensure_leave_balances(test_db) == 0
    assert test_db.query(LeaveBalance).filter(LeaveBalance.user_id == u.id).count() == 1
    assert test_db.query(LeaveBalance).filter(LeaveBalance.user_id == u.id).first().annual_days_remaining == 12


def test_new_user_gets_default_leave_balance(client, test_db):
    token = client.post(
        "/auth/login",
        json={"email": settings.admin_email, "password": settings.admin_password},
    ).json()["access_token"]

    res = client.post(
        "/users",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "email": "newemp@example.com",
            "full_name": "New Employee",
            "password": "password123",
            "role": "employee",
        },
    )
    assert res.status_code == 201
    new_user_id = res.json()["id"]

    bal = test_db.query(LeaveBalance).filter(LeaveBalance.user_id == new_user_id).first()
    assert bal is not None
    assert bal.annual_days_remaining == settings.default_leave_balance


def test_pending_action_and_chat_draft_models(test_db):
    admin = test_db.query(User).filter(User.email == settings.admin_email).first()
    action_id = str(uuid.uuid4())
    pa = PendingAction(
        id=action_id,
        user_id=admin.id,
        action_type=PendingActionTypeEnum.create_ticket,
        payload_json=json.dumps({"title": "VPN issue", "description": "Cannot connect"}),
        status=PendingActionStatusEnum.pending,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
    )
    draft = ChatDraft(
        user_id=admin.id,
        intent="leave",
        draft_json=json.dumps({"start_date": "2027-01-05"}),
    )
    test_db.add(pa)
    test_db.add(draft)
    test_db.commit()

    assert test_db.query(PendingAction).filter(PendingAction.id == action_id).first().status == PendingActionStatusEnum.pending
    assert test_db.query(ChatDraft).filter(ChatDraft.user_id == admin.id).first().intent == "leave"
