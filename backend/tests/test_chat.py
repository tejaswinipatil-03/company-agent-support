from concurrent.futures import TimeoutError as FuturesTimeoutError

import chromadb
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import agent, rag, vector_store
from app.auth import ensure_leave_balances, seed_first_admin
from app.config import settings
from app.database import Base, get_db
from app.main import app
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
    monkeypatch.setattr(agent, "classify_message", lambda question, draft=None: {"intent": "question"})

    yield db, ephemeral_chroma

    app.dependency_overrides.clear()
    db.close()
    Base.metadata.drop_all(bind=TEST_ENGINE)


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=True)


def _login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    token = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_users_and_docs(client: TestClient) -> tuple[dict, dict, dict]:
    admin_headers = _login_headers(client, settings.admin_email, settings.admin_password)

    client.post(
        "/users",
        headers=admin_headers,
        json={
            "email": "emp@example.com",
            "full_name": "Emp",
            "password": "password123",
            "role": "employee",
        },
    )
    client.post(
        "/users",
        headers=admin_headers,
        json={
            "email": "app@example.com",
            "full_name": "Approver",
            "password": "password123",
            "role": "approver",
        },
    )

    emp_headers = _login_headers(client, "emp@example.com", "password123")
    app_headers = _login_headers(client, "app@example.com", "password123")

    client.post(
        "/documents/upload",
        headers=admin_headers,
        files={
            "file": (
                "employee_handbook.pdf",
                _make_pdf_bytes(["Company laptops are replaced every three years by IT support."]),
                "application/pdf",
            )
        },
        data={"allowed_roles": ["employee"]},
    )
    client.post(
        "/documents/upload",
        headers=admin_headers,
        files={
            "file": (
                "approver_rules.pdf",
                _make_pdf_bytes(["Approvers must review travel expense claims within 48 hours."]),
                "application/pdf",
            )
        },
        data={"allowed_roles": ["approver"]},
    )

    return admin_headers, emp_headers, app_headers


def test_ask_requires_auth(client):
    res = client.post("/chat/ask", json={"question": "How many leave days?"})
    assert res.status_code == 401


def test_role_isolation_and_mocked_gemini_citations(client, monkeypatch):
    admin_headers, emp_headers, app_headers = _seed_users_and_docs(client)

    captured_prompts: list[str] = []

    def _mock_gemini(prompt: str) -> str:
        captured_prompts.append(prompt)
        return "Approvers must respond within 48 hours [approver_rules.pdf, page 1]."

    monkeypatch.setattr(rag, "call_gemini", _mock_gemini)

    # Employee cannot access approver_rules.pdf
    emp_res = client.post(
        "/chat/ask",
        headers=emp_headers,
        json={"question": "Within how many hours must approvers review travel expense claims?"},
    )
    assert emp_res.status_code == 200
    assert emp_res.json()["answer"] == "I don't know."
    assert emp_res.json()["sources"] == []
    assert len(captured_prompts) == 0

    # Admin cannot access employee_handbook.pdf because admin role was NOT selected
    admin_res = client.post(
        "/chat/ask",
        headers=admin_headers,
        json={"question": "How often are company laptops replaced by IT support?"},
    )
    assert admin_res.status_code == 200
    assert admin_res.json()["answer"] == "I don't know."
    assert admin_res.json()["sources"] == []
    assert len(captured_prompts) == 0

    # Approver CAN access approver_rules.pdf
    app_res = client.post(
        "/chat/ask",
        headers=app_headers,
        json={"question": "Within how many hours must approvers review travel expense claims?"},
    )
    assert app_res.status_code == 200
    body = app_res.json()
    assert "48 hours" in body["answer"]
    assert body["sources"] == [{"document_name": "approver_rules.pdf", "page": 1}]
    assert len(captured_prompts) == 1
    assert "<CONTEXT_DATA>" in captured_prompts[0]
    assert "</CONTEXT_DATA>" in captured_prompts[0]


def test_unrelated_question_below_threshold_returns_idk(client, monkeypatch):
    _, emp_headers, _ = _seed_users_and_docs(client)

    called = False

    def _mock_gemini(prompt: str) -> str:
        nonlocal called
        called = True
        return "Should not be called"

    monkeypatch.setattr(rag, "call_gemini", _mock_gemini)

    res = client.post(
        "/chat/ask",
        headers=emp_headers,
        json={"question": "What is the boiling point of liquid nitrogen on Mars?"},
    )
    assert res.status_code == 200
    assert res.json()["answer"] == "I don't know."
    assert res.json()["sources"] == []
    assert called is False


def test_gemini_error_and_timeout_handling(client, monkeypatch):
    _, emp_headers, _ = _seed_users_and_docs(client)

    # Missing API key -> 503
    monkeypatch.setattr(settings, "gemini_api_key", "")
    res_503 = client.post(
        "/chat/ask",
        headers=emp_headers,
        json={"question": "How often are company laptops replaced by IT support?"},
    )
    assert res_503.status_code == 503

    # Timeout -> 504
    monkeypatch.setattr(settings, "gemini_api_key", "test-fake-key")

    class _TimeoutExecutor:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def submit(self, fn):
            class _F:
                def result(self, timeout=None):
                    raise FuturesTimeoutError()

            return _F()

    monkeypatch.setattr(rag, "ThreadPoolExecutor", _TimeoutExecutor)
    res_504 = client.post(
        "/chat/ask",
        headers=emp_headers,
        json={"question": "How often are company laptops replaced by IT support?"},
    )
    assert res_504.status_code == 504
    assert "timed out" in res_504.json()["detail"].lower()


def test_gemini_idk_returns_empty_sources(client, monkeypatch):
    _, emp_headers, _ = _seed_users_and_docs(client)

    # Even when chunks match, if Gemini says "I don't know", sources must be empty
    monkeypatch.setattr(rag, "call_gemini", lambda prompt: "I don't know.")
    idk_res = client.post(
        "/chat/ask",
        headers=emp_headers,
        json={"question": "How often are company laptops replaced by IT support?"},
    )
    assert idk_res.status_code == 200
    assert idk_res.json()["answer"] == "I don't know."
    assert idk_res.json()["sources"] == []


def test_gemini_errors_are_logged_and_short_for_user(client, monkeypatch):
    _, emp_headers, _ = _seed_users_and_docs(client)

    # Internal Gemini exception must not be leaked to the user
    class _BrokenClient:
        def __init__(self, *args, **kwargs):
            pass

        class models:
            @staticmethod
            def generate_content(*args, **kwargs):
                raise RuntimeError("secret-internal-gemini-stacktrace")

    monkeypatch.setattr(rag.genai, "Client", _BrokenClient)
    err_res = client.post(
        "/chat/ask",
        headers=emp_headers,
        json={"question": "How often are company laptops replaced by IT support?"},
    )
    assert err_res.status_code == 502
    assert "secret-internal-gemini-stacktrace" not in err_res.json()["detail"]
    assert "temporarily unavailable" in err_res.json()["detail"].lower()


def test_only_cited_retrieved_sources_are_returned(client, monkeypatch):
    admin_headers = _login_headers(client, settings.admin_email, settings.admin_password)
    client.post(
        "/users",
        headers=admin_headers,
        json={
            "email": "emp2@example.com",
            "full_name": "Emp2",
            "password": "password123",
            "role": "employee",
        },
    )
    emp_headers = _login_headers(client, "emp2@example.com", "password123")

    client.post(
        "/documents/upload",
        headers=admin_headers,
        files={
            "file": (
                "it_policy.pdf",
                _make_pdf_bytes(["Company laptops are replaced every 36 months by IT support."]),
                "application/pdf",
            )
        },
        data={"allowed_roles": ["employee"]},
    )
    client.post(
        "/documents/upload",
        headers=admin_headers,
        files={
            "file": (
                "hr_policy.pdf",
                _make_pdf_bytes(["Company laptops must be returned to IT support upon leaving."]),
                "application/pdf",
            )
        },
        data={"allowed_roles": ["employee"]},
    )

    # Gemini cites only it_policy.pdf p.1 and hallucinates fake_doc.pdf p.9
    monkeypatch.setattr(
        rag,
        "call_gemini",
        lambda prompt: "Laptops are replaced every 36 months [it_policy.pdf, page 1] and [fake_doc.pdf, page 9].",
    )

    res = client.post(
        "/chat/ask",
        headers=emp_headers,
        json={"question": "How often are company laptops replaced by IT support?"},
    )
    assert res.status_code == 200
    assert res.json()["sources"] == [{"document_name": "it_policy.pdf", "page": 1}]


def test_hybrid_search_preserves_codes_and_role_filtering(client, monkeypatch):
    admin_headers, emp_headers, _ = _seed_users_and_docs(client)
    vector_store.invalidate_bm25_index()

    monkeypatch.setattr(settings, "search_mode", "hybrid")
    # Admin cannot see employee_handbook.pdf even in hybrid mode
    admin_chunks = vector_store.search_chunks(
        query="laptops IT support", role=vector_store.RoleEnum.admin, mode="hybrid"
    )
    assert all(c["document_name"] != "employee_handbook.pdf" for c in admin_chunks)

    # Upload a doc with policy code TRV-204 for employee
    client.post(
        "/documents/upload",
        headers=admin_headers,
        files={
            "file": (
                "travel.pdf",
                _make_pdf_bytes(["Policy TRV-204 caps domestic meals at $65 per day."]),
                "application/pdf",
            )
        },
        data={"allowed_roles": ["employee"]},
    )

    emp_chunks = vector_store.search_chunks(
        query="TRV-204", role=vector_store.RoleEnum.employee, mode="hybrid"
    )
    assert len(emp_chunks) >= 1
    assert emp_chunks[0]["document_name"] == "travel.pdf"
