import os

import chromadb
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import vector_store
from app.auth import seed_first_admin
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Document, DocumentRole

TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)


def _make_pdf_bytes(text_pages: list[str]) -> bytes:
    """Build a minimal valid multi-page text PDF in pure Python."""
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages
    kids_refs = []
    page_objs = []
    font_obj_num = 3 + len(text_pages) * 2

    for idx, page_text in enumerate(text_pages):
        page_num = 3 + idx * 2
        content_num = page_num + 1
        kids_refs.append(f"{page_num} 0 R")
        safe_text = page_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({safe_text}) Tj ET".encode("latin-1")
        page_objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_num} 0 R /Resources << /Font << /F1 {font_obj_num} 0 R >> >> >>".encode(
                "latin-1"
            )
        )
        page_objs.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream"
        )

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        f"<< /Type /Pages /Kids [{' '.join(kids_refs)}] /Count {len(text_pages)} >>".encode("latin-1")
    )
    objects.extend(page_objs)
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode("latin-1") + obj + b"\nendobj\n")

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(pdf)


@pytest.fixture(autouse=True)
def test_env(tmp_path, monkeypatch):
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

    ephemeral_chroma = chromadb.PersistentClient(
        path=str(tmp_path / "chroma"),
        settings=chromadb.config.Settings(anonymized_telemetry=False),
    )
    monkeypatch.setattr(vector_store, "get_chroma_client", lambda: ephemeral_chroma)
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))

    yield db, ephemeral_chroma, tmp_path / "uploads"

    app.dependency_overrides.clear()
    db.close()
    Base.metadata.drop_all(bind=TEST_ENGINE)


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=True)


def _admin_headers(client: TestClient) -> dict[str, str]:
    token = client.post(
        "/auth/login",
        json={"email": settings.admin_email, "password": settings.admin_password},
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_upload_rejects_invalid_and_oversized_files(client, monkeypatch):
    headers = _admin_headers(client)

    bad_ext = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("notes.txt", b"hello world", "text/plain")},
        data={"allowed_roles": ["employee"]},
    )
    assert bad_ext.status_code == 400

    fake_pdf = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("fake.pdf", b"not actually a pdf", "application/pdf")},
        data={"allowed_roles": ["employee"]},
    )
    assert fake_pdf.status_code == 400

    monkeypatch.setattr(settings, "max_upload_size_mb", 0)
    oversized = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("big.pdf", _make_pdf_bytes(["Hello"]), "application/pdf")},
        data={"allowed_roles": ["employee"]},
    )
    assert oversized.status_code == 413


def test_non_admin_forbidden_from_upload_and_list(client):
    headers = _admin_headers(client)
    client.post(
        "/users",
        headers=headers,
        json={
            "email": "emp@example.com",
            "full_name": "Emp",
            "password": "password123",
            "role": "employee",
        },
    )
    emp_token = client.post(
        "/auth/login",
        json={"email": "emp@example.com", "password": "password123"},
    ).json()["access_token"]
    emp_headers = {"Authorization": f"Bearer {emp_token}"}

    up = client.post(
        "/documents/upload",
        headers=emp_headers,
        files={"file": ("policy.pdf", _make_pdf_bytes(["Leave policy"]), "application/pdf")},
        data={"allowed_roles": ["employee"]},
    )
    assert up.status_code == 403

    lst = client.get("/documents", headers=emp_headers)
    assert lst.status_code == 403


def test_admin_upload_chunks_within_token_limit_and_lists_documents(client, test_env):
    db, chroma, upload_dir = test_env
    headers = _admin_headers(client)

    long_sentence = "Employees receive twenty days of annual leave per calendar year. " * 30
    pdf_bytes = _make_pdf_bytes([long_sentence, "Approvers must review requests within two days."])

    res = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("leave_policy.pdf", pdf_bytes, "application/pdf")},
        data={"allowed_roles": ["employee", "approver"]},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["filename"] == "leave_policy.pdf"
    assert body["page_count"] == 2
    assert body["chunk_count"] >= 2
    assert body["allowed_roles"] == ["approver", "employee"]

    # Stored file uses a safe UUID name, not the original filename
    stored_files = os.listdir(upload_dir)
    assert len(stored_files) == 1
    assert stored_files[0] != "leave_policy.pdf"
    assert stored_files[0].endswith(".pdf")

    # Verify ChromaDB metadata and 256-token limit
    collection = chroma.get_collection("company_docs")
    stored = collection.get(include=["documents", "metadatas"])
    assert len(stored["documents"]) == body["chunk_count"]

    tokenizer = vector_store.get_embedding_model().tokenizer
    for text, meta in zip(stored["documents"], stored["metadatas"]):
        token_count = len(tokenizer.encode(text, add_special_tokens=True))
        assert token_count <= 256
        assert meta["document_name"] == "leave_policy.pdf"
        assert meta["role_employee"] is True
        assert meta["role_approver"] is True
        assert meta["role_admin"] is False

    # Verify GET /documents
    list_res = client.get("/documents", headers=headers)
    assert list_res.status_code == 200
    docs = list_res.json()
    assert len(docs) == 1
    assert docs[0]["filename"] == "leave_policy.pdf"


def test_upload_rollback_on_indexing_failure(client, test_env, monkeypatch):
    db, _, upload_dir = test_env
    headers = _admin_headers(client)

    def _boom(*args, **kwargs):
        raise RuntimeError("ChromaDB unavailable")

    monkeypatch.setattr("app.routers.docs_router.index_document_chunks", _boom)

    res = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("policy.pdf", _make_pdf_bytes(["Policy text"]), "application/pdf")},
        data={"allowed_roles": ["employee"]},
    )
    assert res.status_code == 500
    assert db.query(Document).count() == 0
    assert db.query(DocumentRole).count() == 0
    assert os.listdir(upload_dir) == []


def test_upload_accepts_comma_separated_and_rejects_invalid_roles(client):
    headers = _admin_headers(client)

    # Comma-separated roles (like Swagger UI sends)
    ok_res = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("handbook.pdf", _make_pdf_bytes(["Handbook text"]), "application/pdf")},
        data={"allowed_roles": "employee, approver, admin"},
    )
    assert ok_res.status_code == 201
    assert ok_res.json()["allowed_roles"] == ["admin", "approver", "employee"]

    # Invalid role in comma-separated list -> 422
    bad_comma = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("handbook.pdf", _make_pdf_bytes(["Handbook text"]), "application/pdf")},
        data={"allowed_roles": "employee,superuser"},
    )
    assert bad_comma.status_code == 422

    # Invalid role in repeated list -> 422
    bad_repeated = client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("handbook.pdf", _make_pdf_bytes(["Handbook text"]), "application/pdf")},
        data={"allowed_roles": ["employee", "guest"]},
    )
    assert bad_repeated.status_code == 422
