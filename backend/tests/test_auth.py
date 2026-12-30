from datetime import datetime, timedelta, timezone
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import JWT_ALGORITHM, seed_first_admin
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import RoleEnum, User

# Separate in-memory SQLite test database (never touches real MySQL data)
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


def _login(client: TestClient, email: str, password: str):
    return client.post("/auth/login", json={"email": email, "password": password})


def test_first_admin_seeded_with_hashed_password(test_db):
    admin = test_db.query(User).filter(User.email == settings.admin_email).first()
    assert admin is not None
    assert admin.role == RoleEnum.admin
    assert admin.password_hash != settings.admin_password
    assert admin.password_hash.startswith("$2")

    # Calling seed again must not create duplicates
    seed_first_admin(test_db)
    assert test_db.query(User).filter(User.email == settings.admin_email).count() == 1


def test_login_success_and_failure(client):
    res = _login(client, settings.admin_email, settings.admin_password)
    assert res.status_code == 200
    data = res.json()
    assert "access_token" in data
    assert data["user"]["email"] == settings.admin_email
    assert data["user"]["role"] == "admin"

    bad_pw = _login(client, settings.admin_email, "wrong-password")
    assert bad_pw.status_code == 401

    unknown = _login(client, "nobody@example.com", settings.admin_password)
    assert unknown.status_code == 401
    assert bad_pw.json()["detail"] == unknown.json()["detail"] == "Invalid email or password"


def test_me_and_logout_revokes_token(client):
    token = _login(client, settings.admin_email, settings.admin_password).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me_res = client.get("/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["email"] == settings.admin_email

    logout_res = client.post("/auth/logout", headers=headers)
    assert logout_res.status_code == 200

    after_logout = client.get("/auth/me", headers=headers)
    assert after_logout.status_code == 401


def test_expired_token_rejected(client, test_db):
    admin = test_db.query(User).filter(User.email == settings.admin_email).first()
    expired_payload = {
        "sub": str(admin.id),
        "email": admin.email,
        "role": admin.role.value,
        "jti": uuid.uuid4().hex,
        "iat": datetime.now(timezone.utc) - timedelta(hours=2),
        "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
    }
    expired_token = jwt.encode(expired_payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)

    res = client.get("/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert res.status_code == 401
    assert res.json()["detail"] == "Token has expired"


def test_admin_can_create_users_and_non_admin_forbidden(client):
    admin_token = _login(client, settings.admin_email, settings.admin_password).json()["access_token"]
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    emp_res = client.post(
        "/users",
        headers=admin_headers,
        json={
            "email": "emp@example.com",
            "full_name": "Employee One",
            "password": "password123",
            "role": "employee",
        },
    )
    assert emp_res.status_code == 201
    assert emp_res.json()["role"] == "employee"

    app_res = client.post(
        "/users",
        headers=admin_headers,
        json={
            "email": "approver@example.com",
            "full_name": "Approver One",
            "password": "password123",
            "role": "approver",
        },
    )
    assert app_res.status_code == 201
    assert app_res.json()["role"] == "approver"

    # Employee cannot create users
    emp_token = _login(client, "emp@example.com", "password123").json()["access_token"]
    forbidden_emp = client.post(
        "/users",
        headers={"Authorization": f"Bearer {emp_token}"},
        json={
            "email": "another@example.com",
            "full_name": "Another",
            "password": "password123",
            "role": "employee",
        },
    )
    assert forbidden_emp.status_code == 403

    # Approver cannot create users
    app_token = _login(client, "approver@example.com", "password123").json()["access_token"]
    forbidden_app = client.post(
        "/users",
        headers={"Authorization": f"Bearer {app_token}"},
        json={
            "email": "another2@example.com",
            "full_name": "Another Two",
            "password": "password123",
            "role": "employee",
        },
    )
    assert forbidden_app.status_code == 403
