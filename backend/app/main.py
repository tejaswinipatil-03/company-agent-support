import chromadb
from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text

from app.config import settings

app = FastAPI(title="Enterprise Support AI Agent", version="0.1.0")

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

engine = create_engine(settings.mysql_url, pool_pre_ping=True)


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
