"""主動推播觸發（規格書 4.4）。

里程碑完成、變更單送出 → 推播業主(走 line_push 真實 Line Push API)。
有設定 web_base_url 時，變更單推播會附上業主追蹤頁連結。
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.client import Client
from app.models.cost import ChangeOrder
from app.models.project import Milestone, Project
from app.services import line_push
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

logger = logging.getLogger("push_notify")


async def _push_to_client(db: AsyncSession, project_id, message: str, message_type: MessageType) -> None:
    """送出 Line 推播給案場業主（未綁 Line / 未設 token 時 line_push 內部會略過並記 log）。"""
    project = await db.get(Project, project_id)
    if not project:
        return
    client = await db.get(Client, project.client_id)
    target = client.line_user_id if client else None
    await dispatch(Role.system, Role.client, message_type, [line_push.text_msg(message)], to=target)


def _track_url(project: Project) -> str:
    if not settings.web_base_url:
        return ""
    base = settings.web_base_url.rstrip("/")
    return f"\n{base}/track/{project.line_track_token}"


async def on_milestone_completed(db: AsyncSession, milestone: Milestone) -> None:
    project = await db.get(Project, milestone.project_id)
    name = project.name if project else "您的案場"
    link = _track_url(project) if project else ""
    await _push_to_client(
        db, milestone.project_id, f"{name} 的「{milestone.name}」完成了！附現場照片{link}",
        MessageType.milestone_notice,
    )
    milestone.notified_at = datetime.now(timezone.utc)
    await db.commit()


async def on_change_order_created(db: AsyncSession, order: ChangeOrder) -> None:
    project = await db.get(Project, order.project_id)
    link = _track_url(project) if project else ""
    amount = f"NT${int(order.amount):,}" if order.amount else ""
    await _push_to_client(
        db,
        order.project_id,
        f"您有一筆追加變更「{order.title}」{amount} 需要確認，請點連結查看明細並回覆。{link}",
        MessageType.change_order_notice,
    )
