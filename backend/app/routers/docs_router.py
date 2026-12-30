import os
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.auth import require_role
from app.config import settings
from app.database import get_db
from app.models import Document, DocumentRole, RoleEnum, User
from app.pdf_processor import extract_and_chunk_pdf, validate_pdf_bytes
from app.schemas import DocumentResponse
from app.vector_store import delete_document_chunks, index_document_chunks

router = APIRouter(prefix="/documents", tags=["documents"])


def _parse_allowed_roles(raw_roles: list[str]) -> set[RoleEnum]:
    """Accept repeated form fields or comma-separated role strings and validate them."""
    parsed: set[RoleEnum] = set()
    for item in raw_roles:
        for part in item.split(","):
            token = part.strip()
            if not token:
                continue
            try:
                parsed.add(RoleEnum(token))
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid role '{token}'. Allowed roles: employee, approver, admin",
                ) from exc
    return parsed


@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    allowed_roles: list[str] = Form(..., description="Roles: employee, approver, admin (comma-separated or repeated)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(RoleEnum.admin)),
):
    """Admin-only endpoint to upload, validate, chunk, and index a text-based PDF."""
    unique_roles = _parse_allowed_roles(allowed_roles)
    if not unique_roles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one allowed role must be selected",
        )

    original_filename = os.path.basename(file.filename or "")
    content = await file.read()

    try:
        validate_pdf_bytes(content, original_filename)
        page_count, chunks = extract_and_chunk_pdf(content)
    except OverflowError as exc:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    os.makedirs(settings.upload_dir, exist_ok=True)
    safe_name = f"{uuid.uuid4().hex}.pdf"
    stored_path = os.path.join(settings.upload_dir, safe_name)

    doc: Document | None = None
    try:
        with open(stored_path, "wb") as f:
            f.write(content)

        doc = Document(
            filename=original_filename,
            stored_path=stored_path,
            page_count=page_count,
            chunk_count=len(chunks),
            uploaded_by=current_user.id,
        )
        db.add(doc)
        db.flush()

        for role in unique_roles:
            db.add(DocumentRole(document_id=doc.id, role=role))

        index_document_chunks(
            document_id=doc.id,
            document_name=original_filename,
            chunks=chunks,
            allowed_roles=unique_roles,
        )

        db.commit()
        db.refresh(doc)
    except Exception as exc:
        db.rollback()
        if doc is not None and doc.id is not None:
            try:
                delete_document_chunks(doc.id)
            except Exception:
                pass
        if os.path.exists(stored_path):
            os.remove(stored_path)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store or index document: {exc}",
        ) from exc

    return DocumentResponse(
        id=doc.id,
        filename=doc.filename,
        page_count=doc.page_count,
        chunk_count=doc.chunk_count,
        allowed_roles=sorted(unique_roles, key=lambda r: r.value),
        uploaded_by=doc.uploaded_by,
        created_at=doc.created_at,
    )


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    db: Session = Depends(get_db),
    _: User = Depends(require_role(RoleEnum.admin)),
):
    """Admin-only endpoint to list all uploaded documents and their allowed roles."""
    docs = db.query(Document).order_by(Document.created_at.desc()).all()
    roles_rows = db.query(DocumentRole).all()

    roles_by_doc: dict[int, list[RoleEnum]] = {}
    for row in roles_rows:
        roles_by_doc.setdefault(row.document_id, []).append(row.role)

    return [
        DocumentResponse(
            id=d.id,
            filename=d.filename,
            page_count=d.page_count,
            chunk_count=d.chunk_count,
            allowed_roles=sorted(roles_by_doc.get(d.id, []), key=lambda r: r.value),
            uploaded_by=d.uploaded_by,
            created_at=d.created_at,
        )
        for d in docs
    ]
