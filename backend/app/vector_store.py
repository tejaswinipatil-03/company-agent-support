from functools import lru_cache
import re

import chromadb
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder, SentenceTransformer

from app.config import settings
from app.models import RoleEnum

COLLECTION_NAME = "company_docs"
RRF_K = 60

# Cache of (BM25Okapi, chunk_records) keyed by collection name
_bm25_cache: dict[str, tuple[BM25Okapi, list[dict]]] = {}


def tokenize_for_bm25(text: str) -> list[str]:
    """Tokenize text while preserving hyphenated policy codes like TRV-204."""
    raw_tokens = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower())
    tokens: list[str] = []
    for tok in raw_tokens:
        tokens.append(tok)
        if "-" in tok:
            tokens.extend(part for part in tok.split("-") if part)
    return tokens


@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    """Load and cache the sentence-transformers embedding model."""
    return SentenceTransformer(settings.embedding_model)


@lru_cache(maxsize=1)
def get_reranker_model() -> CrossEncoder:
    """Load and cache the cross-encoder re-ranker model."""
    return CrossEncoder(settings.reranker_model)


def get_chroma_client() -> chromadb.ClientAPI:
    """Create a ChromaDB HTTP client."""
    return chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)


def get_docs_collection(client: chromadb.ClientAPI | None = None):
    """Get or create the company_docs collection."""
    chroma_client = client or get_chroma_client()
    return chroma_client.get_or_create_collection(name=COLLECTION_NAME)


def invalidate_bm25_index(collection_name: str | None = None) -> None:
    """Clear cached BM25 index so the next query rebuilds from ChromaDB."""
    if collection_name is None:
        _bm25_cache.clear()
    else:
        _bm25_cache.pop(collection_name, None)


def _get_bm25_index(client: chromadb.ClientAPI | None = None) -> tuple[BM25Okapi | None, list[dict]]:
    """Return cached BM25 index and chunk records for the active collection."""
    if COLLECTION_NAME in _bm25_cache:
        return _bm25_cache[COLLECTION_NAME]

    collection = get_docs_collection(client)
    if collection.count() == 0:
        return None, []

    data = collection.get(include=["documents", "metadatas"])
    docs = data.get("documents") or []
    metas = data.get("metadatas") or []

    records: list[dict] = []
    corpus_tokens: list[list[str]] = []
    for text, meta in zip(docs, metas):
        records.append(
            {
                "text": text,
                "document_id": int(meta["document_id"]),
                "document_name": meta["document_name"],
                "page": int(meta["page"]),
                "chunk_index": int(meta["chunk_index"]),
                "meta": meta,
            }
        )
        corpus_tokens.append(tokenize_for_bm25(text))

    bm25 = BM25Okapi(corpus_tokens)
    _bm25_cache[COLLECTION_NAME] = (bm25, records)
    return bm25, records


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
    invalidate_bm25_index(COLLECTION_NAME)


def delete_document_chunks(document_id: int, client: chromadb.ClientAPI | None = None) -> None:
    """Remove all vectors for a given document_id from ChromaDB."""
    collection = get_docs_collection(client)
    collection.delete(where={"document_id": document_id})
    invalidate_bm25_index(COLLECTION_NAME)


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
                    "document_id": int(meta["document_id"]),
                    "document_name": meta["document_name"],
                    "page": int(meta["page"]),
                    "chunk_index": int(meta["chunk_index"]),
                    "similarity": similarity,
                }
            )

    return matches


def search_bm25_role_chunks(
    query: str,
    role: RoleEnum,
    top_k: int = 15,
    client: chromadb.ClientAPI | None = None,
) -> list[dict]:
    """Keyword search using BM25 over chunks permitted for the given role."""
    bm25, records = _get_bm25_index(client)
    if bm25 is None or not records:
        return []

    query_tokens = tokenize_for_bm25(query)
    if not query_tokens:
        return []

    role_field = f"role_{role.value}"
    scores = bm25.get_scores(query_tokens)

    scored: list[tuple[float, dict]] = []
    for score, rec in zip(scores, records):
        if rec["meta"].get(role_field) is not True:
            continue
        if score > 0:
            scored.append((float(score), rec))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        {
            "text": rec["text"],
            "document_id": rec["document_id"],
            "document_name": rec["document_name"],
            "page": rec["page"],
            "chunk_index": rec["chunk_index"],
            "bm25_score": score,
        }
        for score, rec in scored[:top_k]
    ]


def search_hybrid_role_chunks(
    query: str,
    role: RoleEnum,
    top_k: int = 5,
    candidate_k: int = 15,
    apply_vector_threshold: bool = True,
    client: chromadb.ClientAPI | None = None,
) -> list[dict]:
    """Combine role-filtered vector and BM25 search using Reciprocal Rank Fusion."""
    vec_threshold = settings.similarity_threshold if apply_vector_threshold else -1.0
    vec_hits = search_role_chunks(
        query=query,
        role=role,
        top_k=candidate_k,
        similarity_threshold=vec_threshold,
        client=client,
    )
    bm25_hits = search_bm25_role_chunks(
        query=query,
        role=role,
        top_k=candidate_k,
        client=client,
    )

    fused: dict[tuple[int, int], dict] = {}
    for rank, item in enumerate(vec_hits, start=1):
        key = (item["document_id"], item["chunk_index"])
        entry = fused.setdefault(key, dict(item, rrf_score=0.0))
        entry["rrf_score"] += 1.0 / (RRF_K + rank)

    for rank, item in enumerate(bm25_hits, start=1):
        key = (item["document_id"], item["chunk_index"])
        entry = fused.setdefault(key, dict(item, rrf_score=0.0))
        entry["rrf_score"] += 1.0 / (RRF_K + rank)

    ranked = sorted(fused.values(), key=lambda x: x["rrf_score"], reverse=True)
    return ranked[:top_k]


def rerank_chunks(
    query: str,
    chunks: list[dict],
    top_k: int = 5,
    score_threshold: float | None = None,
) -> list[dict]:
    """Re-rank candidate chunks with a cross-encoder and filter by threshold."""
    if not chunks:
        return []

    reranker = get_reranker_model()
    pairs = [(query, c["text"]) for c in chunks]
    scores = reranker.predict(pairs)

    threshold = settings.rerank_score_threshold if score_threshold is None else score_threshold
    scored_chunks: list[dict] = []
    for chunk, score in zip(chunks, scores):
        val = float(score)
        if val >= threshold:
            item = dict(chunk)
            item["rerank_score"] = val
            scored_chunks.append(item)

    scored_chunks.sort(key=lambda x: x["rerank_score"], reverse=True)
    return scored_chunks[:top_k]


def search_chunks(
    query: str,
    role: RoleEnum,
    mode: str | None = None,
    top_k: int = 5,
    client: chromadb.ClientAPI | None = None,
) -> list[dict]:
    """Search role-permitted chunks using the configured mode (vector, hybrid, hybrid_rerank)."""
    active_mode = (mode or settings.search_mode).lower().strip()
    if active_mode == "vector":
        return search_role_chunks(query=query, role=role, top_k=top_k, client=client)
    if active_mode == "hybrid":
        return search_hybrid_role_chunks(
            query=query, role=role, top_k=top_k, apply_vector_threshold=True, client=client
        )
    if active_mode == "hybrid_rerank":
        candidates = search_hybrid_role_chunks(
            query=query,
            role=role,
            top_k=15,
            candidate_k=15,
            apply_vector_threshold=False,
            client=client,
        )
        return rerank_chunks(query=query, chunks=candidates, top_k=top_k)

    raise ValueError(f"Unsupported search mode: {active_mode}")
