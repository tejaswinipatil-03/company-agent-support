from fastapi import APIRouter, Depends

from app.auth import get_current_user
from app.models import User
from app.rag import answer_question
from app.schemas import AskRequest, AskResponse

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/ask", response_model=AskResponse)
def ask_question(
    payload: AskRequest,
    current_user: User = Depends(get_current_user),
):
    """Answer a user's question using only documents their role is allowed to see."""
    return answer_question(question=payload.question, role=current_user.role)
