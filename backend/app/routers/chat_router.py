from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agent import cancel_pending_action, confirm_pending_action, run_agent
from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.schemas import ActionIdRequest, AskRequest, AskResponse, ConfirmActionResponse

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/ask", response_model=AskResponse)
def ask_question(
    payload: AskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Route the user's message through the LangGraph support agent."""
    return run_agent(question=payload.question, user=current_user, db=db)


@router.post("/confirm", response_model=ConfirmActionResponse)
def confirm_action(
    payload: ActionIdRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Confirm and execute a server-stored pending action once."""
    return confirm_pending_action(action_id=payload.action_id, user=current_user, db=db)


@router.post("/cancel", response_model=ConfirmActionResponse)
def cancel_action(
    payload: ActionIdRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel a server-stored pending action."""
    return cancel_pending_action(action_id=payload.action_id, user=current_user, db=db)
