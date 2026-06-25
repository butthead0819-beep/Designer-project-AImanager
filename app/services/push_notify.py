"""主動推播觸發（規格書 4.4）。

5 種觸發：里程碑完成、變更單建立、確認逾 48hr、完工前 14 天、保固回覆。
Phase 1 先實作里程碑完成與變更單建立的訊息組裝；
實際 Line Push 於 Phase 2 接上（此處先記錄 notified_at + log）。
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.cost import ChangeOrder
from app.models.project import Milestone, Project

logger = logging.getLogger("push_notify")


async def _push_to_client(db: AsyncSession, project_id, message: str) -> None:
    """組裝並送出推播。Phase 2 改為呼叫 Line Push API。"""
    project = await db.get(Project, project_id)
    if not project:
        return
    client = await db.get(Client, project.client_id)
    target = client.line_user_id if client else None
    # TODO(Phase 2): line_bot_api.push_message(target, TextMessage(text=message))
    logger.info("[PUSH] to=%s msg=%s", target, message)


async def on_milestone_completed(db: AsyncSession, milestone: Milestone) -> None:
    project = await db.get(Project, milestone.project_id)
    name = project.name if project else "您的案場"
    await _push_to_client(
        db, milestone.project_id, f"{name} 的「{milestone.name}」完成了！附現場照片"
    )
    milestone.notified_at = datetime.now(timezone.utc)
    await db.commit()


async def on_change_order_created(db: AsyncSession, order: ChangeOrder) -> None:
    await _push_to_client(
        db, order.project_id, "有一筆追加款需要您確認，點此查看明細"
    )
