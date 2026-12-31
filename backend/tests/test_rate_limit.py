from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import agent, rate_limit
from app.auth import ensure_leave_balances, seed_first_admin
from app.config import settings
from app.database import Base, get_db
from app.main import app

TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def test_db(monkeypatch):
    Base.metadata.create_all(bind=TEST_ENGINE)
    db = TestingSessionLocal()
    seed_first_admin(db)
    ensure_leave_balances(db)

    rate_limit.login_ip_limiter.reset()
    rate_limit.login_email_fail_limiter.reset()
    rate_limit.chat_user_limiter.reset()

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


def test_get_client_ip_trusts_only_internal_proxies():
    # Public peer trying to spoof X-Real-IP is ignored
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.5"),
        headers={"x-real-ip": "1.2.3.4", "x-forwarded-for": "5.6.7.8"},
    )
    assert rate_limit.get_client_ip(untrusted_req) == "203.0.113.5"

    # Internal Docker proxy (Nginx) passing X-Real-IP is trusted
    trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.2"),
        headers={"x-real-ip": "198.51.100.42"},
    )
    assert rate_limit.get_client_ip(trusted_req) == "198.51.100.42"


def test_login_ip_rate_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 2)
    monkeypatch.setattr(settings, "login_fail_limit_per_email", 10)

    r1 = client.post("/auth/login", json={"email": settings.admin_email, "password": "wrong"})
    r2 = client.post("/auth/login", json={"email": settings.admin_email, "password": "wrong"})
    r3 = client.post("/auth/login", json={"email": settings.admin_email, "password": "wrong"})

    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r3.status_code == 429
    assert "too many login attempts" in r3.json()["detail"].lower()
    assert "retry-after" in r3.headers


def test_login_per_email_temporary_block_even_if_ip_changes(client, monkeypatch):
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 100)
    monkeypatch.setattr(settings, "login_fail_limit_per_email", 2)
    monkeypatch.setattr(settings, "login_fail_window_seconds", 60)

    # Different X-Real-IP on each attempt, same email -> still blocked after 2 failures
    f1 = client.post(
        "/auth/login",
        headers={"X-Real-IP": "198.51.100.1"},
        json={"email": settings.admin_email, "password": "wrong"},
    )
    f2 = client.post(
        "/auth/login",
        headers={"X-Real-IP": "198.51.100.2"},
        json={"email": settings.admin_email, "password": "wrong"},
    )
    f3 = client.post(
        "/auth/login",
        headers={"X-Real-IP": "198.51.100.3"},
        json={"email": settings.admin_email, "password": settings.admin_password},
    )
    assert f1.status_code == 401
    assert f2.status_code == 401
    assert f3.status_code == 429
    assert "account" in f3.json()["detail"].lower()

    # Temporary block: once window expires, login succeeds again
    rate_limit.login_email_fail_limiter.clear_key(f"email:{settings.admin_email.lower()}")
    ok = client.post(
        "/auth/login",
        headers={"X-Real-IP": "198.51.100.4"},
        json={"email": settings.admin_email, "password": settings.admin_password},
    )
    assert ok.status_code == 200


def test_chat_rate_limit_is_per_user(client, monkeypatch):
    monkeypatch.setattr(settings, "chat_rate_limit_per_minute", 2)
    monkeypatch.setattr(agent, "classify_message", lambda q, draft=None: {"intent": "out_of_scope"})

    admin_token = client.post(
        "/auth/login",
        json={"email": settings.admin_email, "password": settings.admin_password},
    ).json()["access_token"]
    admin_h = {"Authorization": f"Bearer {admin_token}"}

    client.post(
        "/users",
        headers=admin_h,
        json={"email": "u2@example.com", "full_name": "U2", "password": "password123", "role": "employee"},
    )
    u2_token = client.post(
        "/auth/login",
        json={"email": "u2@example.com", "password": "password123"},
    ).json()["access_token"]
    u2_h = {"Authorization": f"Bearer {u2_token}"}

    # Admin hits chat rate limit on 3rd request
    assert client.post("/chat/ask", headers=admin_h, json={"question": "hi"}).status_code == 200
    assert client.post("/chat/ask", headers=admin_h, json={"question": "hi"}).status_code == 200
    r3 = client.post("/chat/ask", headers=admin_h, json={"question": "hi"})
    assert r3.status_code == 429
    assert "too many chat requests" in r3.json()["detail"].lower()

    # User 2 is NOT blocked by admin's chat limit
    assert client.post("/chat/ask", headers=u2_h, json={"question": "hi"}).status_code == 200
