from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import os
import threading
import uuid

import chromadb
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import agent, rag, vector_store
from app.auth import ensure_leave_balances, hash_password, seed_first_admin
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import (
    ChatDraft,
    LeaveBalance,
    LeaveRequest,
    PendingAction,
    PendingActionStatusEnum,
    PendingActionTypeEnum,
    RoleEnum,
    Ticket,
    User,
)
from app.support_tools import get_today_ist
from tests.test_documents import _make_pdf_bytes

TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def test_env(tmp_path, monkeypatch):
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

    ephemeral_chroma = chromadb.PersistentClient(
        path=str(tmp_path / "chroma"),
        settings=chromadb.config.Settings(anonymized_telemetry=False),
    )
    monkeypatch.setattr(vector_store, "get_chroma_client", lambda: ephemeral_chroma)
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "gemini_api_key", "test-fake-key")

    yield db

    app.dependency_overrides.clear()
    db.close()
    Base.metadata.drop_all(bind=TEST_ENGINE)


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=True)


def _login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    token = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create_employee(client: TestClient, email: str = "emp@example.com") -> dict[str, str]:
    admin_h = _login_headers(client, settings.admin_email, settings.admin_password)
    client.post(
        "/users",
        headers=admin_h,
        json={"email": email, "full_name": "Emp", "password": "password123", "role": "employee"},
    )
    return _login_headers(client, email, "password123")


def _next_monday(start: date) -> date:
    days_ahead = (0 - start.weekday()) % 7
    return start + timedelta(days=7 if days_ahead == 0 else days_ahead)


def test_question_and_out_of_scope_routes(client, monkeypatch):
    admin_h = _login_headers(client, settings.admin_email, settings.admin_password)
    emp_h = _create_employee(client)

    client.post(
        "/documents/upload",
        headers=admin_h,
        files={
            "file": (
                "it.pdf",
                _make_pdf_bytes(["Laptops are replaced every 36 months by IT Support."]),
                "application/pdf",
            )
        },
        data={"allowed_roles": ["employee"]},
    )

    monkeypatch.setattr(agent, "classify_message", lambda q, draft=None: {"intent": "question"})
    monkeypatch.setattr(rag, "call_gemini", lambda p: "Every 36 months [it.pdf, page 1].")

    q_res = client.post("/chat/ask", headers=emp_h, json={"question": "How often are laptops replaced?"})
    assert q_res.status_code == 200
    assert q_res.json()["intent"] == "question"
    assert q_res.json()["sources"] == [{"document_name": "it.pdf", "page": 1}]
    assert q_res.json()["pending_action"] is None

    monkeypatch.setattr(agent, "classify_message", lambda q, draft=None: {"intent": "out_of_scope"})
    oos_res = client.post("/chat/ask", headers=emp_h, json={"question": "Tell me a joke"})
    assert oos_res.status_code == 200
    assert oos_res.json()["intent"] == "out_of_scope"
    assert oos_res.json()["pending_action"] is None


def test_ticket_multiturn_draft_confirm_and_single_use(client, test_env, monkeypatch):
    test_db = test_env
    emp_h = _create_employee(client)

    # Turn 1: missing description -> saved to chat_drafts
    monkeypatch.setattr(
        agent,
        "classify_message",
        lambda q, draft=None: {"intent": "ticket", "title": "VPN broken", "description": None, "category": "it"},
    )
    r1 = client.post("/chat/ask", headers=emp_h, json={"question": "Raise a ticket: VPN broken"})
    assert r1.status_code == 200
    assert r1.json()["pending_action"] is None
    assert test_db.query(ChatDraft).count() == 1

    # Turn 2: supply description -> creates pending_action and clears draft
    monkeypatch.setattr(
        agent,
        "classify_message",
        lambda q, draft=None: {"intent": "ticket", "title": None, "description": "Times out on hotel wifi", "category": None},
    )
    r2 = client.post("/chat/ask", headers=emp_h, json={"question": "Times out on hotel wifi"})
    assert r2.status_code == 200
    pa = r2.json()["pending_action"]
    assert pa is not None
    assert pa["action_type"] == "create_ticket"
    assert test_db.query(ChatDraft).count() == 0
    assert test_db.query(Ticket).count() == 0

    # Confirm creates the ticket
    c1 = client.post("/chat/confirm", headers=emp_h, json={"action_id": pa["action_id"]})
    assert c1.status_code == 200
    assert c1.json()["result"]["title"] == "VPN broken"
    assert test_db.query(Ticket).count() == 1

    # Single-use: confirming again returns 409
    c2 = client.post("/chat/confirm", headers=emp_h, json={"action_id": pa["action_id"]})
    assert c2.status_code == 409


def test_confirm_rechecks_rules_and_rolls_back_on_failure(client, test_env, monkeypatch):
    test_db = test_env
    emp_h = _create_employee(client)

    monkeypatch.setattr(
        agent,
        "classify_message",
        lambda q, draft=None: {
            "intent": "ticket",
            "title": "Printer offline",
            "description": "3rd floor printer",
            "category": "it",
        },
    )
    r = client.post("/chat/ask", headers=emp_h, json={"question": "Ticket for 3rd floor printer"})
    action_id = r.json()["pending_action"]["action_id"]

    # Another identical ticket is created before confirm
    emp_user = test_db.query(User).filter(User.email == "emp@example.com").first()
    test_db.add(
        Ticket(user_id=emp_user.id, title="Printer offline", description="3rd floor printer", category="it")
    )
    test_db.commit()

    # Confirm fails with 409 and rolls back pending_action status to pending (nothing half-saved)
    c = client.post("/chat/confirm", headers=emp_h, json={"action_id": action_id})
    assert c.status_code == 409
    test_db.expire_all()
    pa = test_db.query(PendingAction).filter(PendingAction.id == action_id).first()
    assert pa.status == PendingActionStatusEnum.pending
    assert test_db.query(Ticket).count() == 1


def test_leave_flow_cancel_wrong_user_and_expiry(client, test_env, monkeypatch):
    test_db = test_env
    emp1_h = _create_employee(client, "emp1@example.com")
    emp2_h = _create_employee(client, "emp2@example.com")

    mon = _next_monday(get_today_ist())
    wed = mon + timedelta(days=2)  # 3 weekdays

    monkeypatch.setattr(
        agent,
        "classify_message",
        lambda q, draft=None: {
            "intent": "leave",
            "start_date": mon.isoformat(),
            "end_date": wed.isoformat(),
            "reason": "Family trip",
        },
    )
    r = client.post("/chat/ask", headers=emp1_h, json={"question": "Book leave"})
    pa = r.json()["pending_action"]
    assert pa["details"]["days_requested"] == 3
    assert pa["details"]["start_date"] == mon.isoformat()
    assert pa["details"]["end_date"] == wed.isoformat()

    # Wrong user cannot confirm or cancel
    assert client.post("/chat/confirm", headers=emp2_h, json={"action_id": pa["action_id"]}).status_code == 403
    assert client.post("/chat/cancel", headers=emp2_h, json={"action_id": pa["action_id"]}).status_code == 403

    # Cancel works and prevents subsequent confirm
    cancel_res = client.post("/chat/cancel", headers=emp1_h, json={"action_id": pa["action_id"]})
    assert cancel_res.status_code == 200
    assert client.post("/chat/confirm", headers=emp1_h, json={"action_id": pa["action_id"]}).status_code == 409

    # Expired action returns 400
    emp1 = test_db.query(User).filter(User.email == "emp1@example.com").first()
    expired_id = str(uuid.uuid4())
    test_db.add(
        PendingAction(
            id=expired_id,
            user_id=emp1.id,
            action_type=PendingActionTypeEnum.create_ticket,
            payload_json=json.dumps({"title": "Old", "description": "Old"}),
            status=PendingActionStatusEnum.pending,
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    test_db.commit()
    exp_res = client.post("/chat/confirm", headers=emp1_h, json={"action_id": expired_id})
    assert exp_res.status_code == 400
    assert test_db.query(LeaveRequest).count() == 0


def test_concurrent_confirm_on_separate_mysql_test_db():
    """Verify row locking prevents double confirm on a separate MySQL test DB."""
    root_pw = os.environ.get("MYSQL_ROOT_PASSWORD")
    if not root_pw:
        pytest.skip("MYSQL_ROOT_PASSWORD not set; skipping MySQL concurrency test")

    test_db_name = "company_support_test"
    root_url = URL.create(
        drivername="mysql+pymysql",
        username="root",
        password=root_pw,
        host=settings.mysql_host,
        port=settings.mysql_port,
    )
    root_engine = create_engine(root_url, pool_pre_ping=True)
    with root_engine.begin() as conn:
        conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{test_db_name}`"))

    mysql_test_url = URL.create(
        drivername="mysql+pymysql",
        username="root",
        password=root_pw,
        host=settings.mysql_host,
        port=settings.mysql_port,
        database=test_db_name,
    )
    mysql_engine = create_engine(mysql_test_url, pool_pre_ping=True)
    Base.metadata.drop_all(bind=mysql_engine)
    Base.metadata.create_all(bind=mysql_engine)
    MySQLSession = sessionmaker(autocommit=False, autoflush=False, bind=mysql_engine)

    setup_db = MySQLSession()
    user = User(
        email="doubleconfirm@example.com",
        full_name="Double Confirm",
        password_hash=hash_password("pass123"),
        role=RoleEnum.employee,
    )
    setup_db.add(user)
    setup_db.flush()
    setup_db.add(LeaveBalance(user_id=user.id, annual_days_remaining=20))
    action_id = str(uuid.uuid4())
    setup_db.add(
        PendingAction(
            id=action_id,
            user_id=user.id,
            action_type=PendingActionTypeEnum.create_ticket,
            payload_json=json.dumps({"title": "Double click", "description": "Test", "category": "it"}),
            status=PendingActionStatusEnum.pending,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
    )
    setup_db.commit()
    user_id = user.id
    setup_db.close()

    barrier = threading.Barrier(2)

    def _confirm():
        session = MySQLSession()
        try:
            u = session.query(User).filter(User.id == user_id).first()
            barrier.wait(timeout=10)
            return ("ok", agent.confirm_pending_action(action_id, u, session))
        except Exception as exc:
            session.rollback()
            return ("err", getattr(exc, "status_code", str(exc)))
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_confirm)
        f2 = pool.submit(_confirm)
        r1, r2 = f1.result(), f2.result()

    outcomes = [r1[0], r2[0]]
    assert outcomes.count("ok") == 1
    assert outcomes.count("err") == 1

    verify_db = MySQLSession()
    assert verify_db.query(Ticket).filter(Ticket.user_id == user_id).count() == 1
    verify_db.close()
    Base.metadata.drop_all(bind=mysql_engine)
