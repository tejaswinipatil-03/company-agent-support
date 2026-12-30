from functools import lru_cache

import chromadb
from sentence_transformers import SentenceTransformer

from app.config import settings
from app.models import RoleEnum

COLLECTION_NAME = "company_docs"


@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    """Load and cache the sentence-transformers embedding model."""
    return SentenceTransformer(settings.embedding_model)


def get_chroma_client() -> chromadb.ClientAPI:
    """Create a ChromaDB HTTP client."""
    return chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)


def get_docs_collection(client: chromadb.ClientAPI | None = None):
    """Get or create the company_docs collection."""
    chroma_client = client or get_chroma_client()
    return chroma_client.get_or_create_collection(name=COLLECTION_NAME)


def index_document_chunks(
    document_id: int,
    document_name: str,
    chunks: list[dict],
    allowed_roles: set[RoleEnum],
    client: chromadb.ClientAPI | None = None,
) -> None:
    """Embed and store document chunks in ChromaDB with role metadata."""
    model = get_embedding_model()
    texts = [c["text"] for c in chunks]
    embeddings = model.encode(texts, normalize_embeddings=True).tolist()

    ids = [f"doc_{document_id}_chunk_{i}" for i in range(len(chunks))]
    metadatas = [
        {
            "document_id": document_id,
            "document_name": document_name,
            "page": c["page"],
            "chunk_index": i,
            "role_employee": RoleEnum.employee in allowed_roles,
            "role_approver": RoleEnum.approver in allowed_roles,
            "role_admin": RoleEnum.admin in allowed_roles,
        }
        for i, c in enumerate(chunks)
    ]

    collection = get_docs_collection(client)
    collection.add(
        ids=ids,
        embeddings=embeddings,
        documents=texts,
        metadatas=metadatas,
    )


def delete_document_chunks(document_id: int, client: chromadb.ClientAPI | None = None) -> None:
    """Remove all vectors for a given document_id from ChromaDB."""
    collection = get_docs_collection(client)
    collection.delete(where={"document_id": document_id})


def search_role_chunks(
    query: str,
    role: RoleEnum,
    top_k: int = 5,
    similarity_threshold: float | None = None,
    client: chromadb.ClientAPI | None = None,
) -> list[dict]:
    """Search ChromaDB for chunks the given role is allowed to see."""
    collection = get_docs_collection(client)
    if collection.count() == 0:
        return []

    model = get_embedding_model()
    query_embedding = model.encode([query], normalize_embeddings=True).tolist()

    role_field = f"role_{role.value}"
    results = collection.query(
        query_embeddings=query_embedding,
        n_results=top_k,
        where={role_field: True},
        include=["documents", "metadatas", "distances"],
    )

    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    threshold = settings.similarity_threshold if similarity_threshold is None else similarity_threshold
    matches: list[dict] = []
    for text, meta, dist in zip(docs, metas, distances):
        # Normalized vectors use squared L2 distance: cos_sim = 1 - (dist / 2)
        similarity = 1.0 - (float(dist) / 2.0)
        if similarity >= threshold:
            matches.append(
                {
                    "text": text,
                    "document_name": meta["document_name"],
                    "page": int(meta["page"]),
                    "similarity": similarity,
                }
            )

    return matches
