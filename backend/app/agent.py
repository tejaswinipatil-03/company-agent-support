"""LangGraph support agent with server-side drafts and pending confirmations."""

import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import date, datetime, timedelta, timezone
import json
import logging
from typing import TypedDict
import uuid

from fastapi import HTTPException, status
from google import genai
from google.genai import types
from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from app import rag
from app.config import settings
from app.mcp_server import call_mcp_tool
from app.models import (
    ChatDraft,
    PendingAction,
    PendingActionStatusEnum,
    PendingActionTypeEnum,
    RoleEnum,
    User,
)
from app.schemas import AskResponse, PendingActionSummary
from app.support_tools import (
    create_leave_request_for_user,
    create_ticket_for_user,
    get_today_ist,
)

logger = logging.getLogger(__name__)
AGENT_RECURSION_LIMIT = 10


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _run_async(coro):
    """Run an async coroutine safely whether or not an event loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class AgentState(TypedDict, total=False):
    question: str
    user_id: int
    role: RoleEnum
    db: Session
    intent: str
    extracted: dict
    response: AskResponse


def _load_draft(db: Session, user_id: int) -> ChatDraft | None:
    return db.query(ChatDraft).filter(ChatDraft.user_id == user_id).first()


def _save_draft(db: Session, user_id: int, intent: str, data: dict) -> None:
    draft = _load_draft(db, user_id)
    serialized = json.dumps(data)
    if draft is None:
        db.add(ChatDraft(user_id=user_id, intent=intent, draft_json=serialized))
    else:
        draft.intent = intent
        draft.draft_json = serialized
    db.commit()


def _clear_draft(db: Session, user_id: int) -> None:
    draft = _load_draft(db, user_id)
    if draft is not None:
        db.delete(draft)
        db.commit()


def classify_message(question: str, draft: dict | None = None) -> dict:
    """Classify user message into question, ticket, leave, or out_of_scope using Gemini."""
    if not settings.gemini_api_key or settings.gemini_api_key == "your_gemini_api_key_here":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service is not configured.",
        )

    today_str = get_today_ist().isoformat()
    draft_info = json.dumps(draft) if draft else "none"
    system_prompt = (
        "You are an intent classifier and field extractor for an enterprise support assistant. "
        f"Today's date in Asia/Kolkata is {today_str}. "
        "Return ONLY valid JSON with keys: "
        '"intent" (one of "question", "ticket", "leave", "out_of_scope"), '
        '"title" (string or null), "description" (string or null), "category" (string or null), '
        '"start_date" (YYYY-MM-DD or null), "end_date" (YYYY-MM-DD or null), "reason" (string or null). '
        "Rules: "
        "- Use 'question' for policy/document questions. "
        "- Use 'ticket' when the user wants to report an IT/HR/facility issue or raise a support ticket. "
        "- Use 'leave' when the user wants to apply for time off / vacation / sick leave. "
        "- Use 'out_of_scope' for unrelated chit-chat, jokes, weather, coding help, or personal requests. "
        "- If an active draft is provided and the user supplies missing details, keep the draft's intent and extract the new fields."
    )
    user_prompt = f"Active draft: {draft_info}\nUser message: {question}"

    client = genai.Client(api_key=settings.gemini_api_key)

    def _call() -> str:
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.0,
                response_mime_type="application/json",
            ),
        )
        return (resp.text or "").strip()

    last_err: Exception | None = None
    for _ in range(2):  # Retry limit: max 2 attempts
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                raw = executor.submit(_call).result(timeout=settings.gemini_timeout_seconds)
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get("intent") in {
                "question",
                "ticket",
                "leave",
                "out_of_scope",
            }:
                return parsed
        except FuturesTimeoutError as exc:
            logger.warning("Gemini classifier timed out after %ss", settings.gemini_timeout_seconds)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="The AI service timed out. Please try again.",
            ) from exc
        except HTTPException:
            raise
        except Exception as exc:
            last_err = exc

    logger.exception("Gemini classifier error: %s", last_err)
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="The AI service is temporarily unavailable. Please try again.",
    )


def _classify_node(state: AgentState) -> AgentState:
    draft_row = _load_draft(state["db"], state["user_id"])
    draft_ctx = (
        {"intent": draft_row.intent, **json.loads(draft_row.draft_json)}
        if draft_row is not None
        else None
    )
    result = classify_message(state["question"], draft=draft_ctx)
    return {"intent": result["intent"], "extracted": result}


def _question_node(state: AgentState) -> AgentState:
    rag_resp = rag.answer_question(question=state["question"], role=state["role"])
    return {
        "response": AskResponse(
            answer=rag_resp.answer,
            sources=rag_resp.sources,
            intent="question",
            pending_action=None,
        )
    }


def _ticket_node(state: AgentState) -> AgentState:
    db = state["db"]
    user_id = state["user_id"]
    role = state["role"]
    ext = state.get("extracted", {})

    draft_row = _load_draft(db, user_id)
    merged = json.loads(draft_row.draft_json) if (draft_row and draft_row.intent == "ticket") else {}
    for field in ("title", "description", "category"):
        val = ext.get(field)
        if isinstance(val, str) and val.strip():
            merged[field] = val.strip()

    title = merged.get("title", "").strip()
    description = merged.get("description", "").strip()
    category = merged.get("category", "general").strip() or "general"

    if not title or not description:
        _save_draft(db, user_id, "ticket", merged)
        missing = []
        if not title:
            missing.append("a short title")
        if not description:
            missing.append("a description of the issue")
        return {
            "response": AskResponse(
                answer=f"To raise a support ticket, please provide {' and '.join(missing)}.",
                sources=[],
                intent="ticket",
            )
        }

    dup = _run_async(
        call_mcp_tool(
            "mcp_check_similar_open_ticket",
            {"title": title, "description": description},
            db=db,
            user_id=user_id,
            role=role,
        )
    )
    if dup.get("has_similar"):
        _clear_draft(db, user_id)
        existing = dup["existing_ticket"]
        return {
            "response": AskResponse(
                answer=(
                    f"You already have a similar open ticket (#{existing['id']}: "
                    f"\"{existing['title']}\", status: {existing['status']}). "
                    "A duplicate ticket was not created."
                ),
                sources=[],
                intent="ticket",
            )
        }

    _clear_draft(db, user_id)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.pending_action_expire_minutes)
    payload = {"title": title, "description": description, "category": category}
    pa = PendingAction(
        id=str(uuid.uuid4()),
        user_id=user_id,
        action_type=PendingActionTypeEnum.create_ticket,
        payload_json=json.dumps(payload),
        status=PendingActionStatusEnum.pending,
        expires_at=expires_at,
    )
    db.add(pa)
    db.commit()

    return {
        "response": AskResponse(
            answer=f"Please confirm creating ticket \"{title}\" (category: {category}).",
            sources=[],
            intent="ticket",
            pending_action=PendingActionSummary(
                action_id=pa.id,
                action_type=pa.action_type.value,
                summary=f"Create ticket: {title}",
                details=payload,
                expires_at=expires_at,
            ),
        )
    }


def _leave_node(state: AgentState) -> AgentState:
    db = state["db"]
    user_id = state["user_id"]
    role = state["role"]
    ext = state.get("extracted", {})

    draft_row = _load_draft(db, user_id)
    merged = json.loads(draft_row.draft_json) if (draft_row and draft_row.intent == "leave") else {}
    for field in ("start_date", "end_date", "reason"):
        val = ext.get(field)
        if isinstance(val, str) and val.strip():
            merged[field] = val.strip()

    start_str = merged.get("start_date", "").strip()
    end_str = merged.get("end_date", "").strip() or start_str
    reason = merged.get("reason", "").strip()

    missing = []
    if not start_str:
        missing.append("start date (YYYY-MM-DD)")
    if not reason:
        missing.append("reason")
    if missing:
        _save_draft(db, user_id, "leave", merged)
        return {
            "response": AskResponse(
                answer=f"To submit a leave request, please provide your {' and '.join(missing)}.",
                sources=[],
                intent="leave",
            )
        }

    try:
        date.fromisoformat(start_str)
        date.fromisoformat(end_str)
    except ValueError:
        merged.pop("start_date", None)
        merged.pop("end_date", None)
        _save_draft(db, user_id, "leave", merged)
        return {
            "response": AskResponse(
                answer="Please provide valid dates in YYYY-MM-DD format.",
                sources=[],
                intent="leave",
            )
        }

    try:
        elig = _run_async(
            call_mcp_tool(
                "mcp_check_leave_eligibility",
                {"start_date": start_str, "end_date": end_str},
                db=db,
                user_id=user_id,
                role=role,
            )
        )
    except ValueError as exc:
        merged.pop("start_date", None)
        merged.pop("end_date", None)
        _save_draft(db, user_id, "leave", merged)
        return {
            "response": AskResponse(
                answer=str(exc),
                sources=[],
                intent="leave",
            )
        }

    _clear_draft(db, user_id)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.pending_action_expire_minutes)
    payload = {
        "start_date": elig["start_date"],
        "end_date": elig["end_date"],
        "days_requested": elig["days_requested"],
        "reason": reason,
        "available_days_before": elig["available_days_before"],
        "available_days_after": elig["available_days_after"],
    }
    pa = PendingAction(
        id=str(uuid.uuid4()),
        user_id=user_id,
        action_type=PendingActionTypeEnum.create_leave,
        payload_json=json.dumps(payload),
        status=PendingActionStatusEnum.pending,
        expires_at=expires_at,
    )
    db.add(pa)
    db.commit()

    return {
        "response": AskResponse(
            answer=(
                f"Please confirm leave from {elig['start_date']} to {elig['end_date']} "
                f"({elig['days_requested']} weekday(s); remaining available balance after request: "
                f"{elig['available_days_after']} day(s))."
            ),
            sources=[],
            intent="leave",
            pending_action=PendingActionSummary(
                action_id=pa.id,
                action_type=pa.action_type.value,
                summary=f"Leave: {elig['start_date']} to {elig['end_date']} ({elig['days_requested']} weekdays)",
                details=payload,
                expires_at=expires_at,
            ),
        )
    }


def _out_of_scope_node(state: AgentState) -> AgentState:
    return {
        "response": AskResponse(
            answer="I can help with company policy questions, IT/HR support tickets, and leave requests.",
            sources=[],
            intent="out_of_scope",
        )
    }


def _route_intent(state: AgentState) -> str:
    return f"handle_{state.get('intent', 'question')}"


_graph_builder = StateGraph(AgentState)
_graph_builder.add_node("classify", _classify_node)
_graph_builder.add_node("handle_question", _question_node)
_graph_builder.add_node("handle_ticket", _ticket_node)
_graph_builder.add_node("handle_leave", _leave_node)
_graph_builder.add_node("handle_out_of_scope", _out_of_scope_node)

_graph_builder.set_entry_point("classify")
_graph_builder.add_conditional_edges(
    "classify",
    _route_intent,
    {
        "handle_question": "handle_question",
        "handle_ticket": "handle_ticket",
        "handle_leave": "handle_leave",
        "handle_out_of_scope": "handle_out_of_scope",
    },
)
_graph_builder.add_edge("handle_question", END)
_graph_builder.add_edge("handle_ticket", END)
_graph_builder.add_edge("handle_leave", END)
_graph_builder.add_edge("handle_out_of_scope", END)

support_graph = _graph_builder.compile()


def run_agent(question: str, user: User, db: Session) -> AskResponse:
    """Execute the LangGraph agent for an authenticated user."""
    result = support_graph.invoke(
        {"question": question, "user_id": user.id, "role": user.role, "db": db},
        config={"recursion_limit": AGENT_RECURSION_LIMIT},
    )
    return result["response"]


def confirm_pending_action(action_id: str, user: User, db: Session) -> dict:
    """Lock pending_actions row, re-check all rules, and execute atomically."""
    now = datetime.now(timezone.utc)
    pa = (
        db.query(PendingAction)
        .filter(PendingAction.id == action_id)
        .with_for_update()
        .first()
    )
    if pa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pending action not found")
    if pa.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot confirm another user's action",
        )
    if pa.status != PendingActionStatusEnum.pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Action is already {pa.status.value}",
        )
    if _as_utc(pa.expires_at) <= now:
        pa.status = PendingActionStatusEnum.expired
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirmation has expired. Please submit your request again.",
        )

    payload = json.loads(pa.payload_json)
    try:
        pa.status = PendingActionStatusEnum.confirmed
        if pa.action_type == PendingActionTypeEnum.create_ticket:
            created = create_ticket_for_user(
                db=db,
                user_id=user.id,
                title=payload["title"],
                description=payload["description"],
                category=payload.get("category", "general"),
                commit=False,
            )
        elif pa.action_type == PendingActionTypeEnum.create_leave:
            created = create_leave_request_for_user(
                db=db,
                user_id=user.id,
                start_date=date.fromisoformat(payload["start_date"]),
                end_date=date.fromisoformat(payload["end_date"]),
                reason=payload["reason"],
                commit=False,
            )
        else:
            raise ValueError(f"Unsupported action type: {pa.action_type}")

        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        raise

    return {
        "message": "Action confirmed and executed.",
        "action_id": pa.id,
        "action_type": pa.action_type.value,
        "result": created,
    }


def cancel_pending_action(action_id: str, user: User, db: Session) -> dict:
    """Lock pending_actions row and mark it cancelled."""
    pa = (
        db.query(PendingAction)
        .filter(PendingAction.id == action_id)
        .with_for_update()
        .first()
    )
    if pa is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pending action not found")
    if pa.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot cancel another user's action",
        )
    if pa.status != PendingActionStatusEnum.pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Action is already {pa.status.value}",
        )

    pa.status = PendingActionStatusEnum.cancelled
    db.commit()
    return {
        "message": "Action cancelled.",
        "action_id": pa.id,
        "action_type": pa.action_type.value,
        "result": {},
    }
