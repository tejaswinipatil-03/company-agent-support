import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import os
import threading

from mcp.shared.memory import create_connected_server_and_client_session
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import ensure_leave_balances, hash_password
from app.config import settings
from app.database import Base
from app.mcp_server import call_mcp_tool, mcp
from app.models import LeaveBalance, LeaveRequest, LeaveStatusEnum, RoleEnum, User
from app.support_tools import (
    count_weekdays,
    create_leave_request_for_user,
    get_today_ist,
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
    u1 = User(
        email="emp1@example.com",
        full_name="Employee One",
        password_hash=hash_password("pass123"),
        role=RoleEnum.employee,
    )
    u2 = User(
        email="emp2@example.com",
        full_name="Employee Two",
        password_hash=hash_password("pass123"),
        role=RoleEnum.employee,
    )
    db.add_all([u1, u2])
    db.commit()
    ensure_leave_balances(db)
    yield db, u1, u2
    db.close()
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _next_weekday(start: date, target_weekday: int) -> date:
    days_ahead = (target_weekday - start.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return start + timedelta(days=days_ahead)


def test_mcp_tool_schemas_hide_user_id_and_role():
    async def _list():
        async with create_connected_server_and_client_session(mcp._mcp_server) as session:
            return await session.list_tools()

    tools_res = asyncio.run(_list())
    tool_names = {t.name for t in tools_res.tools}
    assert {
        "mcp_check_similar_open_ticket",
        "mcp_create_ticket",
        "mcp_list_my_tickets",
        "mcp_check_leave_eligibility",
        "mcp_create_leave_request",
        "mcp_list_my_leave",
    }.issubset(tool_names)

    for tool in tools_res.tools:
        props = tool.inputSchema.get("properties", {})
        assert "user_id" not in props
        assert "role" not in props


def test_mcp_ticket_br5_duplicate_and_isolation(test_db):
    db, u1, u2 = test_db

    sim0 = asyncio.run(
        call_mcp_tool(
            "mcp_check_similar_open_ticket",
            {"title": "VPN broken", "description": "WireGuard times out"},
            db=db,
            user_id=u1.id,
            role=RoleEnum.employee,
        )
    )
    assert sim0["has_similar"] is False

    created = asyncio.run(
        call_mcp_tool(
            "mcp_create_ticket",
            {"title": "VPN broken", "description": "WireGuard times out", "category": "it"},
            db=db,
            user_id=u1.id,
            role=RoleEnum.employee,
        )
    )
    assert created["status"] == "open"

    # Same user duplicate blocked
    sim1 = asyncio.run(
        call_mcp_tool(
            "mcp_check_similar_open_ticket",
            {"title": "VPN broken", "description": "WireGuard times out"},
            db=db,
            user_id=u1.id,
            role=RoleEnum.employee,
        )
    )
    assert sim1["has_similar"] is True

    with pytest.raises(ValueError, match="similar open ticket"):
        asyncio.run(
            call_mcp_tool(
                "mcp_create_ticket",
                {"title": "VPN broken", "description": "WireGuard times out"},
                db=db,
                user_id=u1.id,
                role=RoleEnum.employee,
            )
        )

    # Other user's tickets are isolated
    u2_tickets = asyncio.run(
        call_mcp_tool("mcp_list_my_tickets", {}, db=db, user_id=u2.id, role=RoleEnum.employee)
    )
    assert u2_tickets == []


def test_leave_weekdays_past_dates_and_pending_balance_br4(test_db):
    db, u1, _ = test_db
    today = get_today_ist()

    # Friday to Monday = 2 weekdays
    next_fri = _next_weekday(today, 4)
    next_mon = next_fri + timedelta(days=3)
    assert count_weekdays(next_fri, next_mon) == 2

    # Past date rejected
    with pytest.raises(ValueError, match="past"):
        asyncio.run(
            call_mcp_tool(
                "mcp_check_leave_eligibility",
                {
                    "start_date": (today - timedelta(days=1)).isoformat(),
                    "end_date": today.isoformat(),
                },
                db=db,
                user_id=u1.id,
                role=RoleEnum.employee,
            )
        )

    # Weekend-only range rejected
    next_sat = _next_weekday(today, 5)
    next_sun = next_sat + timedelta(days=1)
    with pytest.raises(ValueError, match="no weekdays"):
        asyncio.run(
            call_mcp_tool(
                "mcp_check_leave_eligibility",
                {"start_date": next_sat.isoformat(), "end_date": next_sun.isoformat()},
                db=db,
                user_id=u1.id,
                role=RoleEnum.employee,
            )
        )

    # Set balance to 5 days and create a 3-day pending leave
    bal = db.query(LeaveBalance).filter(LeaveBalance.user_id == u1.id).first()
    bal.annual_days_remaining = 5
    db.commit()

    mon1 = _next_weekday(today, 0)
    wed1 = mon1 + timedelta(days=2)  # 3 weekdays
    res = asyncio.run(
        call_mcp_tool(
            "mcp_create_leave_request",
            {"start_date": mon1.isoformat(), "end_date": wed1.isoformat(), "reason": "Trip"},
            db=db,
            user_id=u1.id,
            role=RoleEnum.employee,
        )
    )
    assert res["days_requested"] == 3
    assert res["available_days_after"] == 2

    # Overlap rejected
    with pytest.raises(ValueError, match="overlap"):
        asyncio.run(
            call_mcp_tool(
                "mcp_check_leave_eligibility",
                {"start_date": wed1.isoformat(), "end_date": wed1.isoformat()},
                db=db,
                user_id=u1.id,
                role=RoleEnum.employee,
            )
        )

    # Non-overlapping 3-day request exceeds remaining 2 available days (5 - 3 pending)
    mon2 = mon1 + timedelta(days=7)
    wed2 = mon2 + timedelta(days=2)
    with pytest.raises(ValueError, match="Insufficient leave balance"):
        asyncio.run(
            call_mcp_tool(
                "mcp_create_leave_request",
                {"start_date": mon2.isoformat(), "end_date": wed2.isoformat(), "reason": "Trip 2"},
                db=db,
                user_id=u1.id,
                role=RoleEnum.employee,
            )
        )


def test_concurrent_leave_requests_on_separate_mysql_test_db():
    """Verify row locking prevents concurrent overbooking on a separate MySQL test DB."""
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
        email="concurrent@example.com",
        full_name="Concurrent User",
        password_hash=hash_password("pass123"),
        role=RoleEnum.employee,
    )
    setup_db.add(user)
    setup_db.flush()
    setup_db.add(LeaveBalance(user_id=user.id, annual_days_remaining=5))
    setup_db.commit()
    user_id = user.id
    setup_db.close()

    today = get_today_ist()
    mon1 = _next_weekday(today, 0)
    thu1 = mon1 + timedelta(days=3)  # 4 weekdays
    mon2 = mon1 + timedelta(days=7)
    thu2 = mon2 + timedelta(days=3)  # 4 weekdays (non-overlapping)

    barrier = threading.Barrier(2)

    def _submit(start_d: date, end_d: date):
        session = MySQLSession()
        try:
            barrier.wait(timeout=10)
            return ("ok", create_leave_request_for_user(session, user_id, start_d, end_d, "Concurrent"))
        except Exception as exc:
            session.rollback()
            return ("err", str(exc))
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_submit, mon1, thu1)
        f2 = pool.submit(_submit, mon2, thu2)
        r1, r2 = f1.result(), f2.result()

    outcomes = [r1[0], r2[0]]
    assert outcomes.count("ok") == 1
    assert outcomes.count("err") == 1

    verify_db = MySQLSession()
    pending_count = (
        verify_db.query(LeaveRequest)
        .filter(LeaveRequest.user_id == user_id, LeaveRequest.status == LeaveStatusEnum.pending)
        .count()
    )
    assert pending_count == 1
    verify_db.close()
    Base.metadata.drop_all(bind=mysql_engine)
