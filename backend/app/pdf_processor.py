from functools import lru_cache
from io import BytesIO

from langchain_text_splitters import SentenceTransformersTokenTextSplitter
from pypdf import PdfReader

from app.config import settings

MAX_EMBEDDING_TOKENS = 256
CHUNK_TOKENS = 200
CHUNK_OVERLAP = 25


@lru_cache(maxsize=1)
def get_token_splitter() -> SentenceTransformersTokenTextSplitter:
    """Cache the token-aware splitter for all-MiniLM-L6-v2."""
    return SentenceTransformersTokenTextSplitter(
        model_name=settings.embedding_model,
        tokens_per_chunk=CHUNK_TOKENS,
        chunk_overlap=CHUNK_OVERLAP,
    )


def validate_pdf_bytes(content: bytes, filename: str) -> None:
    """Validate file extension, non-empty PDF magic bytes, and size limit."""
    if not filename or not filename.lower().endswith(".pdf"):
        raise ValueError("Only .pdf files are allowed")

    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise OverflowError(f"File exceeds the {settings.max_upload_size_mb} MB limit")

    if not content.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF file content")


def extract_and_chunk_pdf(content: bytes) -> tuple[int, list[dict]]:
    """Extract text per page from a PDF and split into token-safe chunks."""
    reader = PdfReader(BytesIO(content))
    page_count = len(reader.pages)
    if page_count == 0:
        raise ValueError("PDF has no pages")

    splitter = get_token_splitter()
    chunks: list[dict] = []

    for page_num, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:
            continue

        page_chunks = splitter.split_text(text)
        for chunk_text in page_chunks:
            cleaned = chunk_text.strip()
            if cleaned:
                chunks.append({"page": page_num, "text": cleaned})

    if not chunks:
        raise ValueError("No extractable text found in PDF. Scanned/OCR PDFs are not supported yet.")

    return page_count, chunks
