"""統包/設計師驗證:通過 / 通過並標記完成 / 退回。

這是【唯一】會推播業主、更新業主可見里程碑的地方(資訊緩衝層的出口)。
任一 Staff 先動作即生效;重複動作會被擋。
"""
import logging
from datetime import date, datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import Milestone, Project
from app.models.staff import StaffMember
from app.repositories.pending_comms import pop_pending, set_pending
from app.services import line_push
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

logger = logging.getLogger("verify_handler")


async def _notify_owner(db: AsyncSession, project: Project, text: str) -> None:
    """推播業主(只有這裡會做)。system→client milestone_notice is allowed — actually pushes."""
    client = await db.get(Client, project.client_id)
    if client and client.line_user_id:
        await dispatch(
            Role.system, Role.client, MessageType.milestone_notice,
            [line_push.text_msg(text)], to=client.line_user_id,
        )


async def _notify_crew(db: AsyncSession, report: CrewReport, text: str, message_type: MessageType) -> None:
    crew = await db.get(Crew, report.crew_id)
    if crew and crew.line_user_id:
        await dispatch(Role.contractor, Role.crew, message_type, [line_push.text_msg(text)], to=crew.line_user_id)


async def apply_reject_reason(db: AsyncSession, report: CrewReport, reason: str) -> None:
    """Persist the reject reason and notify the crew. Single source of truth for
    the reject-notice message, shared by the Line two-step flow and the backend API."""
    report.reject_reason = reason.strip()
    await db.commit()
    stage = "現場回報"
    if report.milestone_id:
        m = await db.get(Milestone, report.milestone_id)
        stage = m.name if m else "現場回報"
    await _notify_crew(
        db, report,
        f"您回報的「{stage}」被退回:{reason.strip()}\n請補拍/處理後重新傳照片。",
        MessageType.reject_notice,
    )


async def handle_verify_postback(
    db: AsyncSession, staff: StaffMember, action: str, report_id: str
) -> list[dict]:
    report = await db.get(CrewReport, report_id)
    if not report:
        return [line_push.text_msg("找不到這筆回報。")]
    if report.status != CrewReportStatus.pending_review:
        who = ""
        if report.reviewed_by_staff_id:
            rb = await db.get(StaffMember, report.reviewed_by_staff_id)
            who = f"由 {rb.name} " if rb else ""
        return [line_push.text_msg(f"這筆回報已{who}處理過({report.status.value})。")]

    project = await db.get(Project, report.project_id) if report.project_id else None
    milestone = await db.get(Milestone, report.milestone_id) if report.milestone_id else None

    if action in ("approve", "approve_complete"):
        report.status = CrewReportStatus.approved
        report.reviewed_by_staff_id = staff.id
        report.reviewed_at = datetime.now(timezone.utc)
        report.mark_completed = action == "approve_complete"

        stage = milestone.name if milestone else "現場"
        if milestone:
            milestone.photos = [*milestone.photos, *report.photos]  # 上架照片
            if report.mark_completed:
                milestone.actual_date = date.today()
                milestone.notified_at = datetime.now(timezone.utc)
        await db.commit()

        # ★ 唯一推播業主的出口 — system→client milestone_notice is allowed and sends
        if project:
            verb = "完成" if report.mark_completed else "有新進度"
            await _notify_owner(
                db, project, f"您的案場「{project.name}」{stage} {verb}了,附現場照片 {len(report.photos)} 張。"
            )
        await _notify_crew(db, report, f"您回報的「{stage}」已通過 ✅,謝謝!", MessageType.dispatch_order)
        done = "並標記完成" if report.mark_completed else ""
        return [line_push.text_msg(f"已通過{done}:{stage}。業主已收到通知。")]

    if action == "reject":
        # 先鎖定(防其他 Staff 重複處理),再等原因
        report.status = CrewReportStatus.rejected
        report.reviewed_by_staff_id = staff.id
        report.reviewed_at = datetime.now(timezone.utc)
        await db.commit()
        if staff.line_user_id:
            await set_pending(db, staff.line_user_id, "staff_reject", str(report.id))
        return [line_push.text_msg("已退回。請直接輸入退回原因(會轉給工班),例如:防水沒做滿,請補做。")]

    return [line_push.text_msg("未知的操作。")]


async def handle_staff_reject_reason(db: AsyncSession, staff: StaffMember, text: str) -> list[dict] | None:
    """若該 Staff 正在補退回原因,處理之;否則回 None 交給其他文字流程。"""
    if not staff.line_user_id:
        return None
    report_id = await pop_pending(db, staff.line_user_id, "staff_reject")
    if not report_id:
        return None
    report = await db.get(CrewReport, report_id)
    if not report:
        return [line_push.text_msg("找不到該回報,原因未送出。")]
    await apply_reject_reason(db, report, text)
    return [line_push.text_msg("已將退回原因轉達工班。")]
