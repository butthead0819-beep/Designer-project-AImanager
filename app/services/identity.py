"""依 Line userId 解析來人角色,供 webhook 分流(工班/內部團隊/業主)。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.crew import BindingStatus, Crew
from app.models.staff import StaffMember


async def resolve_actor(db: AsyncSession, line_user_id: str | None) -> tuple[str, object | None]:
    """回 (kind, obj):kind ∈ crew / staff / client / unknown。優先序:工班 > 內部 > 業主。"""
    if not line_user_id:
        return ("unknown", None)

    crew = (
        await db.execute(
            select(Crew).where(
                Crew.line_user_id == line_user_id,
                Crew.binding_status == BindingStatus.active,
                Crew.active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if crew:
        return ("crew", crew)

    staff = (
        await db.execute(
            select(StaffMember).where(
                StaffMember.line_user_id == line_user_id, StaffMember.active.is_(True)
            )
        )
    ).scalar_one_or_none()
    if staff:
        return ("staff", staff)

    client = (
        await db.execute(select(Client).where(Client.line_user_id == line_user_id))
    ).scalar_one_or_none()
    if client:
        return ("client", client)

    return ("unknown", None)
