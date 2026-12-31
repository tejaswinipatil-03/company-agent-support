from contextlib import asynccontextmanager

import chromadb
from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.auth import ensure_leave_balances, seed_first_admin
from app.config import settings, validate_production_secrets
from app.database import Base, SessionLocal, engine
from app.routers.approvals_router import router as approvals_router
from app.routers.auth_router import router as auth_router
from app.routers.chat_router import router as chat_router
from app.routers.docs_router import router as docs_router
from app.routers.support_router import router as support_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Validate production secrets, create tables, and seed admin/balances on startup."""
    validate_production_secrets()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_first_admin(db)
        ensure_leave_balances(db)
    finally:
        db.close()
    yield


is_prod = settings.app_env.lower() == "production"
app = FastAPI(
    title="Enterprise Support AI Agent",
    version="0.2.0",
    root_path=settings.root_path,
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
    openapi_url=None if is_prod else "/openapi.json",
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(docs_router)
app.include_router(chat_router)
app.include_router(approvals_router)
app.include_router(support_router)


@app.get("/health")
def health_check():
    """Verify connectivity to MySQL and ChromaDB."""
    checks = {"status": "ok", "mysql": "ok", "chromadb": "ok"}
    healthy = True

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        checks["mysql"] = f"error: {exc}"
        healthy = False

    try:
        client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
        client.heartbeat()
    except Exception as exc:
        checks["chromadb"] = f"error: {exc}"
        healthy = False

    if not healthy:
        checks["status"] = "error"
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=checks)

    return checks
