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
from app.repositories.pending_comms import (
    count_pending,
    peek_pending,
    pop_pending,
    pop_pending_ref,
    set_pending,
)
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


async def _project_contractor(db: AsyncSession, project_id) -> StaffMember | None:
    return (
        await db.execute(
            select(StaffMember)
            .join(ProjectStaff, ProjectStaff.staff_id == StaffMember.id)
            .where(
                ProjectStaff.project_id == project_id,
                ProjectStaff.role == StaffRole.contractor,
                StaffMember.active.is_(True),
                StaffMember.line_user_id.isnot(None),
            )
        )
    ).scalars().first()


def _designer_question_msgs(issue: DesignIssue, project: Project, text: str) -> list[dict]:
    """推給設計師的提問卡:可直接回覆作答,或按「轉統包」把工程類問題轉給本案統包。"""
    msgs: list[dict] = []
    if issue.photos:
        msgs.append(line_push.image_msg(issue.photos[0]))
    msgs.append({
        "type": "flex",
        "altText": f"{project.name} 業主提問",
        "contents": {
            "type": "bubble",
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm",
                "contents": [
                    {"type": "text", "text": f"🏠 {project.name} 業主提問", "weight": "bold", "size": "sm", "wrap": True},
                    {"type": "text", "text": text, "wrap": True, "size": "sm"},
                    {"type": "text", "text": "直接回覆本訊息即回答業主;若屬工程/時程問題,可按下方轉給統包。",
                     "wrap": True, "size": "xs", "color": "#999999"},
                ],
            },
            "footer": {
                "type": "box", "layout": "vertical",
                "contents": [
                    {"type": "button", "style": "secondary",
                     "action": {"type": "postback", "label": "轉統包",
                                "data": f"action=fwd_contractor&issue={issue.id}", "displayText": "轉統包"}},
                ],
            },
        },
    })
    return msgs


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


async def _enqueue_question(
    db: AsyncSession, staff: StaffMember, issue: DesignIssue, project: Project,
    sender_role: Role, full_msgs: list[dict],
) -> None:
    """排隊制:隊列空 → 送完整提問卡(開題);隊列非空 → 只送「已排入」通知,不開新題。"""
    n = await count_pending(db, staff.line_user_id, "designer_answer")
    if n == 0:
        await dispatch(sender_role, _staff_role(staff), MessageType.owner_question, full_msgs, to=staff.line_user_id)
    else:
        notice = line_push.text_msg(
            f"📥 收到【{project.name}】業主新提問,已排入第 {n + 1} 順位。\n"
            f"回覆完目前這題後,我會自動送上下一題。"
        )
        await dispatch(sender_role, _staff_role(staff), MessageType.owner_question, [notice], to=staff.line_user_id)
    await set_pending(db, staff.line_user_id, "designer_answer", str(issue.id))


def _staff_role(staff: StaffMember) -> Role:
    return Role.contractor if staff.role == StaffRole.contractor else Role.designer


async def _next_question_msgs(db: AsyncSession, staff: StaffMember) -> list[dict]:
    """答完一題後,把新隊首(若有)開給回覆者;隊列空回 []。"""
    next_ref = await peek_pending(db, staff.line_user_id, "designer_answer")
    if not next_ref:
        return []
    issue = await db.get(DesignIssue, next_ref)
    if not issue:
        return []
    project = await db.get(Project, issue.project_id)
    remaining = await count_pending(db, staff.line_user_id, "designer_answer")
    head = [line_push.text_msg(f"📬 下一題(還有 {remaining} 題待回覆):")]
    if staff.role == StaffRole.designer:
        return head + _designer_question_msgs(issue, project, issue.detail or issue.title or "")
    body = []
    if issue.photos:
        body.append(line_push.image_msg(issue.photos[0]))
    body.append(line_push.text_msg(
        f"🏠 {project.name} 業主提問:\n{issue.detail or issue.title or ''}\n\n請直接回覆本訊息回覆業主。"
    ))
    return head + body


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
        msgs = _designer_question_msgs(issue, project, text)
        await _enqueue_question(db, designer, issue, project, Role.client, msgs)
        return [line_push.text_msg("✅ 已將您的問題轉給設計師,有回覆會立刻通知您。")]

    # 無設計師:直接落給本案統包,不再假裝設計師會回覆(避免死信)。
    contractor = await _project_contractor(db, issue.project_id)
    if contractor:
        msgs = []
        if issue.photos:
            msgs.append(line_push.image_msg(issue.photos[0]))
        msgs.append(line_push.text_msg(
            f"🏠 {project.name} 業主提問(本案未指派設計師,請您協助回覆):\n{text}\n\n請直接回覆本訊息回覆業主。"
        ))
        await _enqueue_question(db, contractor, issue, project, Role.client, msgs)
        return [line_push.text_msg("✅ 已將您的問題轉給團隊,有回覆會立刻通知您。")]

    logger.info("[OWNER_QA] no designer/contractor Line for project %s; issue %s waiting in backend", project.id, issue.id)
    return [line_push.text_msg("✅ 已記錄您的問題,團隊會盡快回覆您。")]


async def forward_to_contractor(db: AsyncSession, staff: StaffMember, issue_id: str) -> list[dict]:
    """設計師按「轉統包」:把業主提問(含回覆責任)轉給本案統包。"""
    issue = await db.get(DesignIssue, issue_id) if issue_id else None
    if not issue:
        return [line_push.text_msg("找不到這則提問,可能已處理。")]
    project = await db.get(Project, issue.project_id)
    contractor = await _project_contractor(db, issue.project_id)
    if not contractor or not contractor.line_user_id:
        return [line_push.text_msg("本案目前沒有可聯絡的統包,請線下協調。")]
    # 轉移回覆責任:從設計師隊列移除「這一筆」(不一定是隊首),改由統包排隊持有。
    await pop_pending_ref(db, staff.line_user_id, "designer_answer", str(issue.id))
    q = issue.detail or issue.title or ""
    msgs = []
    if issue.photos:
        msgs.append(line_push.image_msg(issue.photos[0]))
    msgs.append(line_push.text_msg(
        f"🔁 {staff.name} 轉來 {project.name} 業主提問:\n{q}\n\n請直接回覆本訊息回覆業主。"
    ))
    await _enqueue_question(db, contractor, issue, project, Role.designer, msgs)
    out = [line_push.text_msg(f"✅ 已把這則提問轉給統包 {contractor.name},改由統包回覆業主。")]
    # 若轉走的正是隊首,把新隊首開給設計師,維持「一次一題」節奏。
    out += await _next_question_msgs(db, staff)
    return out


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
    # 回覆者可能是設計師,也可能是被轉來的統包 → 依實際角色標示發話者。
    answerer = (await db.execute(
        select(StaffMember).where(StaffMember.line_user_id == line_user_id)
    )).scalars().first()
    pname = project.name if project else ""
    if client and client.line_user_id:
        is_contractor = answerer is not None and answerer.role == StaffRole.contractor
        who = "統包" if is_contractor else "設計師"
        sender_role = Role.contractor if is_contractor else Role.designer
        await dispatch(
            sender_role, Role.client, MessageType.designer_answer,
            [line_push.text_msg(f"💬 {who}回覆您的提問「{issue.title}」:\n{text}")],
            to=client.line_user_id,
        )
        out = [line_push.text_msg(f"✅ 已回覆【{pname}】業主。")]
    else:
        out = [line_push.text_msg(f"✅ 已記錄【{pname}】的回覆(業主未綁定 Line,無法即時通知)。")]
    # 排隊制:答完隊首,自動送上下一題。
    if answerer:
        out += await _next_question_msgs(db, answerer)
    return out
