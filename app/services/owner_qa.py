"""業主問與答(照片+問題 → 設計師回覆)。

流程:
1. 業主傳照片 → 存 R2 → 建 DesignIssue(raised_by=業主, open) → 請業主補문字
2. 業主接著傳文字 → 當問題內容 → 推給該案設計師(Line)→ 設計師進入待回覆
3. 設計師在 Line 回覆 → 答案推回業主

待補/待回覆狀態以 DB 持久化(pending_comms table),重啟不遺失。
"""
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.design_issue import DesignIssue, DesignIssueStatus
from app.models.project import Project
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.repositories.pending_comms import pop_pending, set_pending
from app.services import line_push
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role
from app.services.crew_handler import _store_line_image

logger = logging.getLogger("owner_qa")


async def _client_project(db: AsyncSession, client: Client) -> Project | None:
    return (
        await db.execute(
            select(Project).where(Project.client_id == client.id).order_by(Project.created_at)
        )
    ).scalars().first()


async def _project_designer(db: AsyncSession, project_id) -> StaffMember | None:
    return (
        await db.execute(
            select(StaffMember)
            .join(ProjectStaff, ProjectStaff.staff_id == StaffMember.id)
            .where(
                ProjectStaff.project_id == project_id,
                ProjectStaff.role == StaffRole.designer,
                StaffMember.active.is_(True),
                StaffMember.line_user_id.isnot(None),
            )
        )
    ).scalars().first()


async def handle_owner_image(db: AsyncSession, client: Client, message_id: str, line_user_id: str) -> list[dict]:
    """業主傳照片 → 開一筆提問,等補文字。"""
    project = await _client_project(db, client)
    if not project:
        return [line_push.text_msg("收到照片,但找不到您的案場資料,請聯絡我們。")]
    photo_url = await _store_line_image(message_id)
    issue = DesignIssue(
        project_id=project.id, title="業主提問(待補充)", raised_by="業主",
        photos=[photo_url], status=DesignIssueStatus.open,
    )
    db.add(issue)
    await db.commit()
    await db.refresh(issue)
    await set_pending(db, line_user_id, "owner_question", str(issue.id))
    return [line_push.text_msg("📷 收到照片!請接著用文字描述您的問題,我會轉給設計師回覆。")]


async def handle_owner_text(db: AsyncSession, line_user_id: str, text: str) -> list[dict] | None:
    """業主有待補問題時,把文字當問題內容並轉給設計師;否則回 None(交給一般問答)。"""
    issue_id = await pop_pending(db, line_user_id, "owner_question")
    if not issue_id:
        return None
    issue = await db.get(DesignIssue, issue_id)
    if not issue:
        return None
    issue.detail = text
    issue.title = (text[:40] + "…") if len(text) > 40 else text
    await db.commit()

    designer = await _project_designer(db, issue.project_id)
    project = await db.get(Project, issue.project_id)
    if designer:
        msgs = []
        if issue.photos:
            msgs.append(line_push.image_msg(issue.photos[0]))
        msgs.append(line_push.text_msg(
            f"🏠 {project.name} 業主提問:\n{text}\n\n請直接回覆本訊息回答,我會轉給業主。"
        ))
        await dispatch(Role.client, Role.designer, MessageType.owner_question, msgs, to=designer.line_user_id)
        await set_pending(db, designer.line_user_id, "designer_answer", str(issue.id))
        return [line_push.text_msg("✅ 已將您的問題轉給設計師,有回覆會立刻通知您。")]

    logger.info("[OWNER_QA] no designer Line for project %s; issue %s waiting in backend", project.id, issue.id)
    return [line_push.text_msg("✅ 已記錄您的問題,設計師確認後會回覆您。")]


async def handle_designer_answer(db: AsyncSession, line_user_id: str, text: str) -> list[dict] | None:
    """設計師有待回覆問題時,把文字當答案並推回業主;否則回 None。"""
    issue_id = await pop_pending(db, line_user_id, "designer_answer")
    if not issue_id:
        return None
    issue = await db.get(DesignIssue, issue_id)
    if not issue:
        return None
    issue.answer = text
    issue.status = DesignIssueStatus.answered
    await db.commit()

    project = await db.get(Project, issue.project_id)
    client = await db.get(Client, project.client_id) if project else None
    if client and client.line_user_id:
        await dispatch(
            Role.designer, Role.client, MessageType.designer_answer,
            [line_push.text_msg(f"💬 設計師回覆您的提問「{issue.title}」:\n{text}")],
            to=client.line_user_id,
        )
        return [line_push.text_msg("✅ 已回覆業主。")]
    return [line_push.text_msg("✅ 已記錄回覆(業主未綁定 Line,無法即時通知)。")]
