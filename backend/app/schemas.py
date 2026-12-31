from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import RoleEnum


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=6)
    role: RoleEnum


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: RoleEnum
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    page_count: int
    chunk_count: int
    allowed_roles: list[RoleEnum]
    uploaded_by: int
    created_at: datetime


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class SourceCitation(BaseModel):
    document_name: str
    page: int


class PendingActionSummary(BaseModel):
    action_id: str
    action_type: str
    summary: str
    details: dict
    expires_at: datetime


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceCitation] = []
    intent: str = "question"
    pending_action: PendingActionSummary | None = None


class ActionIdRequest(BaseModel):
    action_id: str = Field(min_length=1, max_length=36)


class ConfirmActionResponse(BaseModel):
    message: str
    action_id: str
    action_type: str
    result: dict


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=500)


class PendingApprovalItem(BaseModel):
    id: int
    user_id: int
    user_email: str
    user_name: str
    start_date: str
    end_date: str
    days_requested: int
    reason: str
    status: str
    created_at: datetime | None = None


class ApprovalDecisionResponse(BaseModel):
    id: int
    status: str
    approver_id: int
    decision_note: str | None = None
    annual_days_remaining: int
