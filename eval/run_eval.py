"""Stage 2 evaluation script for retrieval and answer accuracy.

Uses an isolated MySQL database (company_support_eval) and ChromaDB collection
(company_docs_eval) so live application data is never touched.
"""

import argparse
import json
import os
from pathlib import Path
import re
import time

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import rag, vector_store
from app.auth import hash_password
from app.config import settings
from app.database import Base
from app.models import Document, DocumentRole, RoleEnum, User
from app.pdf_processor import extract_and_chunk_pdf

EVAL_DB_NAME = "company_support_eval"
EVAL_COLLECTION_NAME = "company_docs_eval"

EVAL_DOC_ROLES: dict[str, list[RoleEnum]] = {
    "employee_handbook.pdf": [RoleEnum.employee, RoleEnum.approver, RoleEnum.admin],
    "it_security_policy.pdf": [RoleEnum.employee, RoleEnum.approver, RoleEnum.admin],
    "travel_expense_policy.pdf": [RoleEnum.employee, RoleEnum.approver],
    "approver_guidelines.pdf": [RoleEnum.approver],
    "admin_ops_manual.pdf": [RoleEnum.admin],
}


def setup_eval_storage(eval_dir: Path) -> None:
    """Create isolated eval MySQL DB & Chroma collection and index the 5 eval PDFs."""
    root_pw = os.environ.get("MYSQL_ROOT_PASSWORD", "")
    root_url = (
        f"mysql+pymysql://root:{root_pw}@{settings.mysql_host}:{settings.mysql_port}/"
    )
    root_engine = create_engine(root_url, pool_pre_ping=True)
    with root_engine.begin() as conn:
        conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{EVAL_DB_NAME}`"))

    eval_db_url = (
        f"mysql+pymysql://root:{root_pw}@{settings.mysql_host}:{settings.mysql_port}/{EVAL_DB_NAME}"
    )
    eval_engine = create_engine(eval_db_url, pool_pre_ping=True)
    Base.metadata.drop_all(bind=eval_engine)
    Base.metadata.create_all(bind=eval_engine)

    EvalSession = sessionmaker(autocommit=False, autoflush=False, bind=eval_engine)
    db = EvalSession()

    # Point vector_store to the isolated eval collection only in this process
    vector_store.COLLECTION_NAME = EVAL_COLLECTION_NAME
    chroma_client = vector_store.get_chroma_client()
    try:
        chroma_client.delete_collection(name=EVAL_COLLECTION_NAME)
    except Exception:
        pass

    try:
        admin = User(
            email="eval-admin@example.com",
            full_name="Eval Admin",
            password_hash=hash_password("eval-password"),
            role=RoleEnum.admin,
        )
        db.add(admin)
        db.flush()

        docs_dir = eval_dir / "docs"
        for filename, roles in EVAL_DOC_ROLES.items():
            pdf_path = docs_dir / filename
            content = pdf_path.read_bytes()
            page_count, chunks = extract_and_chunk_pdf(content)

            doc = Document(
                filename=filename,
                stored_path=str(pdf_path),
                page_count=page_count,
                chunk_count=len(chunks),
                uploaded_by=admin.id,
            )
            db.add(doc)
            db.flush()
            for r in roles:
                db.add(DocumentRole(document_id=doc.id, role=r))

            vector_store.index_document_chunks(
                document_id=doc.id,
                document_name=filename,
                chunks=chunks,
                allowed_roles=set(roles),
                client=chroma_client,
            )
        db.commit()
    finally:
        db.close()


def check_role_leak(chunks: list[dict], role: RoleEnum) -> bool:
    """Return True if any retrieved chunk belongs to a doc the role cannot access."""
    for chunk in chunks:
        doc_name = chunk.get("document_name")
        allowed = EVAL_DOC_ROLES.get(doc_name, [])
        if role not in allowed:
            return True
    return False


def evaluate_retrieval(chunks: list[dict], item: dict) -> tuple[bool, bool, float]:
    """Compute Hit@1, Hit@5, and reciprocal rank for an answerable item."""
    target_doc = item["expected_doc"]
    target_page = item["expected_page"]
    hit1 = False
    hit5 = False
    rr = 0.0

    for rank, chunk in enumerate(chunks[:5], start=1):
        if chunk["document_name"] == target_doc and chunk["page"] == target_page:
            if rank == 1:
                hit1 = True
            hit5 = True
            rr = 1.0 / rank
            break
    return hit1, hit5, rr


def is_idk(answer: str) -> bool:
    norm = answer.lower().strip()
    return norm.rstrip(".") == "i don't know" or norm.startswith("i don't know")


def _fact_matches(fact_expr: str, answer_lower: str) -> bool:
    """Match a fact (or |-separated alternatives) on whole-word boundaries."""
    alternatives = [alt.strip() for alt in fact_expr.split("|") if alt.strip()]
    for alt in alternatives:
        pattern = rf"\b{re.escape(alt.lower())}\b"
        if re.search(pattern, answer_lower):
            return True
    return False


def evaluate_answer(answer: str, sources: list[dict], item: dict) -> tuple[bool, bool]:
    """Check answer correctness and citation accuracy."""
    if item["should_refuse"]:
        correct = is_idk(answer) and len(sources) == 0
        return correct, True

    ans_lower = answer.lower()
    facts_ok = all(_fact_matches(fact, ans_lower) for fact in item["expected_facts"])
    citation_ok = any(
        s["document_name"] == item["expected_doc"] and s["page"] == item["expected_page"]
        for s in sources
    )
    return facts_ok, citation_ok


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((p / 100.0) * (len(ordered) - 1))))
    return ordered[idx]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Stage 2 evaluation.")
    parser.add_argument("--split", choices=["tune", "test", "all"], default="tune")
    parser.add_argument(
        "--mode",
        choices=["vector", "hybrid", "hybrid_rerank"],
        default="vector",
        help="Search mode to evaluate",
    )
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--delay", type=float, default=4.5, help="Seconds between Gemini calls")
    parser.add_argument("--output", type=str, default="")
    parser.add_argument("--skip-setup", action="store_true")
    parser.add_argument("--ids", type=str, default="", help="Comma-separated question IDs to run")
    parser.add_argument("--merge", action="store_true", help="Merge into existing output file without overwriting other IDs")
    args = parser.parse_args()

    eval_dir = Path(__file__).resolve().parent
    if not args.skip_setup:
        print("Setting up isolated eval DB and ChromaDB collection...")
        setup_eval_storage(eval_dir)
    else:
        vector_store.COLLECTION_NAME = EVAL_COLLECTION_NAME

    questions = json.loads((eval_dir / "eval_set.json").read_text(encoding="utf-8"))
    if args.split != "all":
        questions = [q for q in questions if q["split"] == args.split]
    if args.ids:
        target_ids = {i.strip() for i in args.ids.split(",") if i.strip()}
        questions = [q for q in questions if q["id"] in target_ids]

    out_name = args.output or (
        f"results_{args.mode}_{'retrieval' if args.retrieval_only else 'full'}_{args.split}.json"
    )
    out_path = eval_dir / out_name

    existing_by_id: dict[str, dict] = {}
    if args.merge and out_path.exists():
        for rec in json.loads(out_path.read_text(encoding="utf-8")):
            existing_by_id[rec["id"]] = rec

    results: list[dict] = []
    answerable_count = 0
    hit1_sum = 0
    hit5_sum = 0
    mrr_sum = 0.0
    role_leaks = 0
    would_call_gemini = 0

    correct_answers = 0
    wrong_answers = 0
    api_errors = 0
    citation_hits = 0
    latencies: list[float] = []

    for idx, item in enumerate(questions):
        role = RoleEnum(item["role"])
        t0 = time.perf_counter()
        chunks = vector_store.search_chunks(
            query=item["question"], role=role, mode=args.mode, top_k=5
        )
        retrieval_sec = time.perf_counter() - t0

        leaked = check_role_leak(chunks, role)
        if leaked:
            role_leaks += 1

        hit1 = hit5 = False
        rr = 0.0
        if not item["should_refuse"]:
            answerable_count += 1
            hit1, hit5, rr = evaluate_retrieval(chunks, item)
            hit1_sum += int(hit1)
            hit5_sum += int(hit5)
            mrr_sum += rr

        if chunks:
            would_call_gemini += 1

        record: dict = {
            "id": item["id"],
            "split": item["split"],
            "category": item["category"],
            "role": item["role"],
            "question": item["question"],
            "expected_answer": item["expected_answer"],
            "expected_doc": item["expected_doc"],
            "expected_page": item["expected_page"],
            "should_refuse": item["should_refuse"],
            "role_leaked": leaked,
            "hit_at_1": hit1 if not item["should_refuse"] else None,
            "hit_at_5": hit5 if not item["should_refuse"] else None,
            "mrr": rr if not item["should_refuse"] else None,
            "retrieved_chunks": [
                {
                    "document_name": c["document_name"],
                    "page": c["page"],
                    "score": round(
                        c.get("rerank_score", c.get("rrf_score", c.get("similarity", 0.0))), 4
                    ),
                    "text": c["text"],
                }
                for c in chunks
            ],
            "retrieval_latency_sec": round(retrieval_sec, 4),
        }

        if not args.retrieval_only:
            t_ans = time.perf_counter()
            if not chunks:
                actual_answer = "I don't know."
                actual_sources: list[dict] = []
                api_error = None
            else:
                if idx > 0 and args.delay > 0:
                    time.sleep(args.delay)
                try:
                    settings_prev = settings.search_mode
                    settings.search_mode = args.mode
                    resp = rag.answer_question(question=item["question"], role=role)
                    settings.search_mode = settings_prev
                    actual_answer = resp.answer
                    actual_sources = [s.model_dump() for s in resp.sources]
                    api_error = None
                except HTTPException as exc:
                    actual_answer = ""
                    actual_sources = []
                    api_error = f"HTTP {exc.status_code}: {exc.detail}"
                except Exception as exc:
                    actual_answer = ""
                    actual_sources = []
                    api_error = str(exc)

            total_sec = time.perf_counter() - t_ans + retrieval_sec
            latencies.append(total_sec)

            if api_error is not None:
                api_errors += 1
                ans_ok = False
                cit_ok = False
            else:
                ans_ok, cit_ok = evaluate_answer(actual_answer, actual_sources, item)
                if ans_ok:
                    correct_answers += 1
                else:
                    wrong_answers += 1
                if not item["should_refuse"] and cit_ok:
                    citation_hits += 1

            record.update(
                {
                    "actual_answer": actual_answer,
                    "actual_sources": actual_sources,
                    "answer_correct": ans_ok if api_error is None else None,
                    "citation_correct": cit_ok if api_error is None else None,
                    "api_error": api_error,
                    "total_latency_sec": round(total_sec, 4),
                }
            )

        results.append(record)
        existing_by_id[record["id"]] = record
        merged = list(existing_by_id.values()) if args.merge else results
        out_path.write_text(json.dumps(merged, indent=2), encoding="utf-8")

    print("\n=== EVALUATION SUMMARY ===")
    print(f"Mode: {args.mode} | Split: {args.split} | Questions: {len(questions)} (Answerable: {answerable_count})")
    print(f"Role Leaks: {role_leaks} / {len(questions)}")
    if answerable_count > 0:
        print(f"Hit@1: {hit1_sum}/{answerable_count} ({hit1_sum / answerable_count:.1%})")
        print(f"Hit@5: {hit5_sum}/{answerable_count} ({hit5_sum / answerable_count:.1%})")
        print(f"MRR:   {mrr_sum / answerable_count:.3f}")
    if args.retrieval_only:
        print(f"Estimated Gemini API calls for full run on this split: {would_call_gemini}")
    else:
        evaluated = correct_answers + wrong_answers
        acc = (correct_answers / evaluated) if evaluated else 0.0
        cit = (citation_hits / answerable_count) if answerable_count else 0.0
        avg_lat = (sum(latencies) / len(latencies)) if latencies else 0.0
        p95_lat = percentile(latencies, 95)
        print(f"Answer Accuracy (excl. API errors): {correct_answers}/{evaluated} ({acc:.1%})")
        print(f"Wrong Answers: {wrong_answers}")
        print(f"API Errors:    {api_errors}")
        print(f"Citation Accuracy (answerable): {citation_hits}/{answerable_count} ({cit:.1%})")
        print(f"Latency avg / p95: {avg_lat:.2f}s / {p95_lat:.2f}s")
    print(f"Saved detailed results to: {out_path}")


if __name__ == "__main__":
    main()
