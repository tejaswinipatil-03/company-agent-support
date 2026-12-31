from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agent import cancel_pending_action, confirm_pending_action, run_agent
from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import User
from app.rate_limit import chat_user_limiter
from app.schemas import ActionIdRequest, AskRequest, AskResponse, ConfirmActionResponse

router = APIRouter(prefix="/chat", tags=["chat"])


def _enforce_chat_limit(user: User) -> None:
    chat_user_limiter.check_and_hit(
        key=f"user:{user.id}",
        limit=settings.chat_rate_limit_per_minute,
        window_seconds=60,
        detail="Too many chat requests. Please wait a moment and try again.",
    )


@router.post("/ask", response_model=AskResponse)
def ask_question(
    payload: AskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Route the user's message through the LangGraph support agent."""
    _enforce_chat_limit(current_user)
    return run_agent(question=payload.question, user=current_user, db=db)


@router.post("/confirm", response_model=ConfirmActionResponse)
def confirm_action(
    payload: ActionIdRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Confirm and execute a server-stored pending action once."""
    _enforce_chat_limit(current_user)
    return confirm_pending_action(action_id=payload.action_id, user=current_user, db=db)


@router.post("/cancel", response_model=ConfirmActionResponse)
def cancel_action(
    payload: ActionIdRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel a server-stored pending action."""
    _enforce_chat_limit(current_user)
    return cancel_pending_action(action_id=payload.action_id, user=current_user, db=db)
