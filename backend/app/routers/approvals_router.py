from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import require_role
from app.database import get_db
from app.models import LeaveBalance, LeaveRequest, LeaveStatusEnum, RoleEnum, User
from app.schemas import ApprovalDecisionRequest, ApprovalDecisionResponse, PendingApprovalItem

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("/pending", response_model=list[PendingApprovalItem])
def list_pending_approvals(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(RoleEnum.approver)),
):
    """List pending leave requests from other users for approver review."""
    rows = (
        db.query(LeaveRequest, User)
        .join(User, LeaveRequest.user_id == User.id)
        .filter(
            LeaveRequest.status == LeaveStatusEnum.pending,
            LeaveRequest.user_id != current_user.id,
        )
        .order_by(LeaveRequest.created_at.asc())
        .all()
    )
    return [
        PendingApprovalItem(
            id=req.id,
            user_id=req.user_id,
            user_email=u.email,
            user_name=u.full_name,
            start_date=req.start_date.isoformat(),
            end_date=req.end_date.isoformat(),
            days_requested=req.days_requested,
            reason=req.reason,
            status=req.status.value,
            created_at=req.created_at,
        )
        for req, u in rows
    ]


def decide_leave_request(
    request_id: int,
    decision: str,
    note: str | None,
    approver: User,
    db: Session,
) -> ApprovalDecisionResponse:
    """Approve or reject a pending leave request with consistent row locking."""
    target_row = db.query(LeaveRequest.user_id).filter(LeaveRequest.id == request_id).first()
    if target_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Leave request not found")

    requester_id = target_row[0]
    if requester_id == approver.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot approve or reject your own leave request",
        )

    # End the initial read snapshot so row locks read the latest committed state
    db.rollback()

    # Always lock leave_balances first, then leave_requests (consistent order everywhere)
    balance = (
        db.query(LeaveBalance)
        .filter(LeaveBalance.user_id == requester_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if balance is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Requester leave balance not found"
        )

    user_requests = (
        db.query(LeaveRequest)
        .filter(LeaveRequest.user_id == requester_id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    req = next((r for r in user_requests if r.id == request_id), None)
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Leave request not found")

    if req.status != LeaveStatusEnum.pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Leave request is already {req.status.value}",
        )

    now = datetime.now(timezone.utc)
    if decision == "rejected":
        req.status = LeaveStatusEnum.rejected
        req.approver_id = approver.id
        req.decision_note = note
        req.decided_at = now
        db.commit()
        return ApprovalDecisionResponse(
            id=req.id,
            status=req.status.value,
            approver_id=approver.id,
            decision_note=req.decision_note,
            annual_days_remaining=balance.annual_days_remaining,
        )

    if req.days_requested > balance.annual_days_remaining:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Insufficient remaining leave balance to approve this request",
        )

    for other in user_requests:
        if (
            other.id != req.id
            and other.status == LeaveStatusEnum.approved
            and other.start_date <= req.end_date
            and other.end_date >= req.start_date
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Leave dates overlap with an already approved request",
            )

    balance.annual_days_remaining -= req.days_requested
    req.status = LeaveStatusEnum.approved
    req.approver_id = approver.id
    req.decision_note = note
    req.decided_at = now
    db.commit()

    return ApprovalDecisionResponse(
        id=req.id,
        status=req.status.value,
        approver_id=approver.id,
        decision_note=req.decision_note,
        annual_days_remaining=balance.annual_days_remaining,
    )


@router.post("/{request_id}/decide", response_model=ApprovalDecisionResponse)
def decide_approval(
    request_id: int,
    payload: ApprovalDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(RoleEnum.approver)),
):
    """Approve or reject a pending leave request."""
    return decide_leave_request(
        request_id=request_id,
        decision=payload.decision,
        note=payload.note,
        approver=current_user,
        db=db,
    )
