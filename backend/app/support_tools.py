from datetime import date, datetime, timedelta
import re
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    LeaveBalance,
    LeaveRequest,
    LeaveStatusEnum,
    Ticket,
    TicketStatusEnum,
)


def get_today_ist() -> date:
    """Return today's date in the configured application timezone (Asia/Kolkata)."""
    return datetime.now(ZoneInfo(settings.app_timezone)).date()


def count_weekdays(start_date: date, end_date: date) -> int:
    """Count Monday-Friday days between start_date and end_date inclusive."""
    days = 0
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            days += 1
        current += timedelta(days=1)
    return days


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def check_similar_open_ticket(
    db: Session, user_id: int, title: str, description: str
) -> dict:
    """BR5: Check if the user already has a similar open/in-progress ticket."""
    open_tickets = (
        db.query(Ticket)
        .filter(
            Ticket.user_id == user_id,
            Ticket.status.in_([TicketStatusEnum.open, TicketStatusEnum.in_progress]),
        )
        .order_by(Ticket.created_at.desc())
        .all()
    )

    incoming_title = title.strip().lower()
    incoming_tokens = _tokens(f"{title} {description}")

    for t in open_tickets:
        if t.title.strip().lower() == incoming_title:
            return {
                "has_similar": True,
                "existing_ticket": {
                    "id": t.id,
                    "title": t.title,
                    "status": t.status.value,
                },
            }
        existing_tokens = _tokens(f"{t.title} {t.description}")
        if incoming_tokens and existing_tokens:
            overlap = len(incoming_tokens & existing_tokens) / len(
                incoming_tokens | existing_tokens
            )
            if overlap >= 0.6:
                return {
                    "has_similar": True,
                    "existing_ticket": {
                        "id": t.id,
                        "title": t.title,
                        "status": t.status.value,
                    },
                }

    return {"has_similar": False, "existing_ticket": None}


def create_ticket_for_user(
    db: Session,
    user_id: int,
    title: str,
    description: str,
    category: str = "general",
    commit: bool = True,
) -> dict:
    """Create a support ticket after verifying no similar open ticket exists (BR5)."""
    dup = check_similar_open_ticket(db, user_id, title, description)
    if dup["has_similar"]:
        existing = dup["existing_ticket"]
        raise ValueError(
            f"A similar open ticket already exists (#{existing['id']}: {existing['title']})."
        )

    ticket = Ticket(
        user_id=user_id,
        title=title.strip(),
        description=description.strip(),
        category=(category or "general").strip(),
        status=TicketStatusEnum.open,
    )
    db.add(ticket)
    if commit:
        db.commit()
        db.refresh(ticket)
    else:
        db.flush()
    return {
        "id": ticket.id,
        "title": ticket.title,
        "description": ticket.description,
        "category": ticket.category,
        "status": ticket.status.value,
    }


def list_tickets_for_user(db: Session, user_id: int) -> list[dict]:
    """List only tickets belonging to user_id."""
    rows = (
        db.query(Ticket)
        .filter(Ticket.user_id == user_id)
        .order_by(Ticket.created_at.desc())
        .all()
    )
    return [
        {
            "id": t.id,
            "title": t.title,
            "description": t.description,
            "category": t.category,
            "status": t.status.value,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in rows
    ]


def _validate_and_lock_leave(
    db: Session, user_id: int, start_date: date, end_date: date
) -> tuple[int, int]:
    """Lock leave_balances first, then leave_requests, and validate BR4 rules."""
    today = get_today_ist()
    if start_date < today:
        raise ValueError(f"Start date {start_date.isoformat()} cannot be in the past (today is {today.isoformat()}).")
    if end_date < start_date:
        raise ValueError("End date cannot be before start date.")

    days_requested = count_weekdays(start_date, end_date)
    if days_requested <= 0:
        raise ValueError("Selected date range contains no weekdays (Monday-Friday).")

    # Always lock leave_balances first in the same order everywhere
    balance = (
        db.query(LeaveBalance)
        .filter(LeaveBalance.user_id == user_id)
        .with_for_update()
        .first()
    )
    if balance is None:
        raise ValueError("Leave balance record not found for user.")

    active_requests = (
        db.query(LeaveRequest)
        .filter(
            LeaveRequest.user_id == user_id,
            LeaveRequest.status.in_([LeaveStatusEnum.pending, LeaveStatusEnum.approved]),
        )
        .with_for_update()
        .all()
    )

    pending_days = sum(
        r.days_requested for r in active_requests if r.status == LeaveStatusEnum.pending
    )
    available_days = balance.annual_days_remaining - pending_days
    if days_requested > available_days:
        raise ValueError(
            f"Insufficient leave balance: requested {days_requested} weekday(s), "
            f"but only {available_days} day(s) available (after {pending_days} pending)."
        )

    for req in active_requests:
        if req.start_date <= end_date and req.end_date >= start_date:
            raise ValueError(
                f"Leave dates overlap with an existing {req.status.value} request "
                f"({req.start_date.isoformat()} to {req.end_date.isoformat()})."
            )

    return days_requested, available_days


def check_leave_eligibility_for_user(
    db: Session, user_id: int, start_date: date, end_date: date
) -> dict:
    """BR4: Validate dates, weekdays, pending+remaining balance, and overlaps."""
    days_requested, available_days = _validate_and_lock_leave(db, user_id, start_date, end_date)
    return {
        "eligible": True,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "days_requested": days_requested,
        "available_days_before": available_days,
        "available_days_after": available_days - days_requested,
    }


def create_leave_request_for_user(
    db: Session,
    user_id: int,
    start_date: date,
    end_date: date,
    reason: str,
    commit: bool = True,
) -> dict:
    """Create a pending leave request with row-level locking on balance and requests."""
    days_requested, available_days = _validate_and_lock_leave(db, user_id, start_date, end_date)

    req = LeaveRequest(
        user_id=user_id,
        start_date=start_date,
        end_date=end_date,
        days_requested=days_requested,
        reason=reason.strip(),
        status=LeaveStatusEnum.pending,
    )
    db.add(req)
    if commit:
        db.commit()
        db.refresh(req)
    else:
        db.flush()
    return {
        "id": req.id,
        "start_date": req.start_date.isoformat(),
        "end_date": req.end_date.isoformat(),
        "days_requested": req.days_requested,
        "reason": req.reason,
        "status": req.status.value,
        "available_days_after": available_days - days_requested,
    }


def list_leave_for_user(db: Session, user_id: int) -> dict:
    """Return the user's leave balance and their leave requests."""
    balance = db.query(LeaveBalance).filter(LeaveBalance.user_id == user_id).first()
    requests = (
        db.query(LeaveRequest)
        .filter(LeaveRequest.user_id == user_id)
        .order_by(LeaveRequest.created_at.desc())
        .all()
    )
    pending_days = sum(r.days_requested for r in requests if r.status == LeaveStatusEnum.pending)
    remaining = balance.annual_days_remaining if balance else 0
    return {
        "annual_days_remaining": remaining,
        "pending_days": pending_days,
        "available_days": remaining - pending_days,
        "requests": [
            {
                "id": r.id,
                "start_date": r.start_date.isoformat(),
                "end_date": r.end_date.isoformat(),
                "days_requested": r.days_requested,
                "reason": r.reason,
                "status": r.status.value,
                "decision_note": r.decision_note,
            }
            for r in requests
        ],
    }
