"""Internal MCP tool server for tickets and leave.

Never exposed on a public port. Caller identity (user_id, role, db) is injected
on the server via ContextVars and is never part of any MCP tool schema.
"""

from contextvars import ContextVar
from datetime import date
import json

from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from sqlalchemy.orm import Session

from app.models import RoleEnum
from app.support_tools import (
    check_leave_eligibility_for_user,
    check_similar_open_ticket,
    create_leave_request_for_user,
    create_ticket_for_user,
    list_leave_for_user,
    list_tickets_for_user,
)

_current_user_id: ContextVar[int | None] = ContextVar("_current_user_id", default=None)
_current_user_role: ContextVar[RoleEnum | None] = ContextVar("_current_user_role", default=None)
_current_db: ContextVar[Session | None] = ContextVar("_current_db", default=None)

mcp = FastMCP("company-support-mcp")


def _require_context() -> tuple[Session, int, RoleEnum]:
    db = _current_db.get()
    user_id = _current_user_id.get()
    role = _current_user_role.get()
    if db is None or user_id is None or role is None:
        raise RuntimeError("Server authentication context is missing")
    return db, user_id, role


@mcp.tool()
def mcp_check_similar_open_ticket(title: str, description: str) -> str:
    """Check if the current user already has a similar open support ticket."""
    db, user_id, _ = _require_context()
    result = check_similar_open_ticket(db, user_id, title, description)
    return json.dumps(result)


@mcp.tool()
def mcp_create_ticket(title: str, description: str, category: str = "general") -> str:
    """Create a new support ticket for the current user."""
    db, user_id, _ = _require_context()
    result = create_ticket_for_user(db, user_id, title, description, category)
    return json.dumps(result)


@mcp.tool()
def mcp_list_my_tickets() -> str:
    """List support tickets belonging to the current user."""
    db, user_id, _ = _require_context()
    return json.dumps(list_tickets_for_user(db, user_id))


@mcp.tool()
def mcp_check_leave_eligibility(start_date: str, end_date: str) -> str:
    """Check if the current user is eligible for leave between YYYY-MM-DD dates."""
    db, user_id, _ = _require_context()
    result = check_leave_eligibility_for_user(
        db, user_id, date.fromisoformat(start_date), date.fromisoformat(end_date)
    )
    return json.dumps(result)


@mcp.tool()
def mcp_create_leave_request(start_date: str, end_date: str, reason: str) -> str:
    """Submit a pending leave request for the current user between YYYY-MM-DD dates."""
    db, user_id, _ = _require_context()
    result = create_leave_request_for_user(
        db, user_id, date.fromisoformat(start_date), date.fromisoformat(end_date), reason
    )
    return json.dumps(result)


@mcp.tool()
def mcp_list_my_leave() -> str:
    """List the current user's leave balance and leave requests."""
    db, user_id, _ = _require_context()
    return json.dumps(list_leave_for_user(db, user_id))


async def call_mcp_tool(
    tool_name: str,
    arguments: dict,
    db: Session,
    user_id: int,
    role: RoleEnum,
) -> dict:
    """Execute an MCP tool over an in-memory MCP ClientSession with server-injected identity."""
    t_db = _current_db.set(db)
    t_uid = _current_user_id.set(user_id)
    t_role = _current_user_role.set(role)
    err_text: str | None = None
    text_out = "{}"
    try:
        async with create_connected_server_and_client_session(mcp._mcp_server) as session:
            result = await session.call_tool(tool_name, arguments)
            if result.isError:
                err_text = result.content[0].text if result.content else "MCP tool error"
            else:
                text_out = result.content[0].text if result.content else "{}"
    finally:
        _current_db.reset(t_db)
        _current_user_id.reset(t_uid)
        _current_user_role.reset(t_role)

    if err_text is not None:
        raise ValueError(err_text)
    return json.loads(text_out)
