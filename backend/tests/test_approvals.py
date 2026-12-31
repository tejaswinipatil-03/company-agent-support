from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import os
import threading

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import ensure_leave_balances, hash_password, seed_first_admin
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import LeaveBalance, LeaveRequest, LeaveStatusEnum, RoleEnum, User
from app.routers.approvals_router import decide_leave_request
from app.support_tools import create_leave_request_for_user, get_today_ist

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


def _login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    token = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _next_monday(start: date) -> date:
    days_ahead = (0 - start.weekday()) % 7
    return start + timedelta(days=7 if days_ahead == 0 else days_ahead)


def test_approval_flow_br3_self_approval_and_balance_deduction(client, test_db):
    admin_h = _login_headers(client, settings.admin_email, settings.admin_password)
    client.post(
        "/users",
        headers=admin_h,
        json={"email": "emp@example.com", "full_name": "Emp", "password": "password123", "role": "employee"},
    )
    client.post(
        "/users",
        headers=admin_h,
        json={"email": "app1@example.com", "full_name": "Approver 1", "password": "password123", "role": "approver"},
    )
    client.post(
        "/users",
        headers=admin_h,
        json={"email": "app2@example.com", "full_name": "Approver 2", "password": "password123", "role": "approver"},
    )

    emp_h = _login_headers(client, "emp@example.com", "password123")
    app1_h = _login_headers(client, "app1@example.com", "password123")
    app2_h = _login_headers(client, "app2@example.com", "password123")

    emp = test_db.query(User).filter(User.email == "emp@example.com").first()
    app1 = test_db.query(User).filter(User.email == "app1@example.com").first()

    mon = _next_monday(get_today_ist())
    wed = mon + timedelta(days=2)  # 3 weekdays

    emp_req = create_leave_request_for_user(test_db, emp.id, mon, wed, "Vacation")
    app1_req = create_leave_request_for_user(test_db, app1.id, mon, wed, "Personal")

    # Employee cannot access approvals
    assert client.get("/approvals/pending", headers=emp_h).status_code == 403

    # Approver 1 sees emp's request, NOT their own request
    pending_list = client.get("/approvals/pending", headers=app1_h).json()
    assert [p["id"] for p in pending_list] == [emp_req["id"]]

    # BR3: Approver 1 cannot approve or reject their own request
    self_res = client.post(
        f"/approvals/{app1_req['id']}/decide",
        headers=app1_h,
        json={"decision": "approved"},
    )
    assert self_res.status_code == 403

    # Approver 1 approves emp's request -> balance deducted from 20 to 17
    ok_res = client.post(
        f"/approvals/{emp_req['id']}/decide",
        headers=app1_h,
        json={"decision": "approved", "note": "Enjoy"},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["status"] == "approved"
    assert ok_res.json()["annual_days_remaining"] == 17

    # Double approve / second approver gets 409 Conflict
    dup_res = client.post(
        f"/approvals/{emp_req['id']}/decide",
        headers=app2_h,
        json={"decision": "approved"},
    )
    assert dup_res.status_code == 409

    # Approver 2 rejects app1's request -> app1 balance stays 20
    rej_res = client.post(
        f"/approvals/{app1_req['id']}/decide",
        headers=app2_h,
        json={"decision": "rejected", "note": "Busy week"},
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["status"] == "rejected"
    assert rej_res.json()["annual_days_remaining"] == 20

    # GET /leave and GET /tickets work for authenticated user
    leave_data = client.get("/leave", headers=emp_h).json()
    assert leave_data["annual_days_remaining"] == 17
    assert leave_data["pending_days"] == 0
    assert client.get("/tickets", headers=emp_h).json() == []


def test_concurrent_double_approve_on_separate_mysql_test_db():
    """Verify row locking prevents two approvers from deducting balance twice."""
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
    emp = User(
        email="emp_race@example.com",
        full_name="Emp Race",
        password_hash=hash_password("pass123"),
        role=RoleEnum.employee,
    )
    app1 = User(
        email="app1_race@example.com",
        full_name="App 1",
        password_hash=hash_password("pass123"),
        role=RoleEnum.approver,
    )
    app2 = User(
        email="app2_race@example.com",
        full_name="App 2",
        password_hash=hash_password("pass123"),
        role=RoleEnum.approver,
    )
    setup_db.add_all([emp, app1, app2])
    setup_db.flush()
    setup_db.add(LeaveBalance(user_id=emp.id, annual_days_remaining=20))
    setup_db.commit()

    mon = _next_monday(get_today_ist())
    wed = mon + timedelta(days=2)  # 3 weekdays
    req = create_leave_request_for_user(setup_db, emp.id, mon, wed, "Concurrent approval")
    req_id = req["id"]
    emp_id = emp.id
    app1_id = app1.id
    app2_id = app2.id
    setup_db.close()

    barrier = threading.Barrier(2)

    def _approve(approver_id: int):
        session = MySQLSession()
        try:
            approver = session.query(User).filter(User.id == approver_id).first()
            barrier.wait(timeout=10)
            res = decide_leave_request(req_id, "approved", "OK", approver, session)
            return ("ok", res.annual_days_remaining)
        except Exception as exc:
            session.rollback()
            return ("err", getattr(exc, "status_code", str(exc)))
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_approve, app1_id)
        f2 = pool.submit(_approve, app2_id)
        r1, r2 = f1.result(), f2.result()

    outcomes = [r1[0], r2[0]]
    assert outcomes.count("ok") == 1
    assert outcomes.count("err") == 1

    verify_db = MySQLSession()
    bal = verify_db.query(LeaveBalance).filter(LeaveBalance.user_id == emp_id).first()
    leave_row = verify_db.query(LeaveRequest).filter(LeaveRequest.id == req_id).first()
    assert bal.annual_days_remaining == 17  # deducted once (20 - 3)
    assert leave_row.status == LeaveStatusEnum.approved
    verify_db.close()
    Base.metadata.drop_all(bind=mysql_engine)
