from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.support_tools import list_leave_for_user, list_tickets_for_user

router = APIRouter(tags=["support"])


@router.get("/tickets")
def get_my_tickets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List support tickets belonging to the current user."""
    return list_tickets_for_user(db, current_user.id)


@router.get("/leave")
def get_my_leave(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the current user's leave balance and leave requests."""
    return list_leave_for_user(db, current_user.id)
