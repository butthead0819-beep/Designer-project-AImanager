"""統包/設計師驗證:通過 / 通過並標記完成 / 退回。

這是【唯一】會推播業主、更新業主可見里程碑的地方(資訊緩衝層的出口)。
任一 Staff 先動作即生效;重複動作會被擋。
"""
import logging
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import CrewAssignment, Milestone, Project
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


async def _count_work_day(db: AsyncSession, report: CrewReport) -> CrewAssignment | None:
    """Count one work day on the matching CrewAssignment for this report.

    Finds the assignment whose date range covers the report's work date (report.created_at.date()),
    falling back to the single not-done assignment if no range covers it.  Increments actual_days
    only for the FIRST approved report of that project+crew on that work date (dedupe via DB
    query).  Returns the matched assignment (possibly unchanged on dedupe), or None.  Never raises.
    """
    try:
        await db.refresh(report)
        if not report.project_id or not report.crew_id:
            return None
        work_date = report.created_at.date() if report.created_at else None
        if not work_date:
            return None

        assignments = (
            await db.execute(
                select(CrewAssignment).where(
                    CrewAssignment.project_id == report.project_id,
                    CrewAssignment.crew_id == report.crew_id,
                )
            )
        ).scalars().all()
        if not assignments:
            return None

        matched = next(
            (a for a in assignments
             if a.date_start and a.date_end and a.date_start <= work_date <= a.date_end),
            None,
        )
        if matched is None:
            not_done = [a for a in assignments if a.status != "done"]
            matched = not_done[0] if len(not_done) == 1 else None
        if matched is None:
            return None

        other_approved = (
            await db.execute(
                select(CrewReport).where(
                    CrewReport.project_id == report.project_id,
                    CrewReport.crew_id == report.crew_id,
                    CrewReport.status == CrewReportStatus.approved,
                    CrewReport.id != report.id,
                )
            )
        ).scalars().all()
        same_day = [r for r in other_approved if r.created_at and r.created_at.date() == work_date]

        if not same_day:
            matched.actual_days = (matched.actual_days or 0) + 1
            if matched.status == "scheduled":
                matched.status = "in_progress"

        return matched
    except Exception:
        logger.exception("_count_work_day failed silently")
        return None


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


async def _next_review_msgs(db: AsyncSession, staff: StaffMember) -> list[dict]:
    """排隊審查:送上隊首那件待審卡;已被他人/後台處理的過期件自動跳過並清出隊列。"""
    if not staff.line_user_id:
        return []
    while True:
        ref = await peek_pending(db, staff.line_user_id, "staff_review")
        if not ref:
            return []
        report = await db.get(CrewReport, ref)
        if report and report.status == CrewReportStatus.pending_review:
            project = await db.get(Project, report.project_id) if report.project_id else None
            crew = await db.get(Crew, report.crew_id)
            if project and crew:
                break
        await pop_pending_ref(db, staff.line_user_id, "staff_review", ref)  # 過期/缺資料件
    from app.services.crew_handler import build_review_flex  # 延遲載入避免循環引用
    milestone = await db.get(Milestone, report.milestone_id) if report.milestone_id else None
    remaining = await count_pending(db, staff.line_user_id, "staff_review")
    return [
        line_push.text_msg(f"📬 下一件待審(還有 {remaining} 件):"),
        build_review_flex(report, project, crew, milestone),
    ]


async def handle_verify_postback(
    db: AsyncSession, staff: StaffMember, action: str, report_id: str
) -> list[dict]:
    # 角色分權:工程回報的審查、退回、完工確認是統包職權;設計師唯讀。
    if staff.role != StaffRole.contractor:
        return [line_push.text_msg("工程進度的審查與完工確認由統包負責,設計師無需操作此步驟。")]
    report = await db.get(CrewReport, report_id)
    if not report:
        return [line_push.text_msg("找不到這筆回報。")]
    if report.status != CrewReportStatus.pending_review:
        who = ""
        if report.reviewed_by_staff_id:
            rb = await db.get(StaffMember, report.reviewed_by_staff_id)
            who = f"由 {rb.name} " if rb else ""
        # 過期卡(已被他人/後台處理):從本人待審隊列移除,順帶送上下一件。
        if staff.line_user_id:
            await pop_pending_ref(db, staff.line_user_id, "staff_review", str(report.id))
        out = [line_push.text_msg(f"這筆回報已{who}處理過({report.status.value})。")]
        out += await _next_review_msgs(db, staff)
        return out

    project = await db.get(Project, report.project_id) if report.project_id else None
    milestone = await db.get(Milestone, report.milestone_id) if report.milestone_id else None

    # A7: scope guard — acting staff must be assigned to this project
    if report.project_id:
        assigned = (await db.execute(
            select(ProjectStaff.id)
            .where(
                ProjectStaff.project_id == report.project_id,
                ProjectStaff.staff_id == staff.id,
            )
            .limit(1)
        )).scalar_one_or_none()
        if assigned is None:
            has_project_staff = (await db.execute(
                select(ProjectStaff.id)
                .where(ProjectStaff.project_id == report.project_id)
                .limit(1)
            )).scalar_one_or_none()
            if has_project_staff is not None:
                return [line_push.text_msg("這不是您負責的案場,無法審查。")]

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

        # Count work day + set done on approve_complete (defensive — never aborts notifications)
        matched = await _count_work_day(db, report)
        if matched is not None:
            if action == "approve_complete":
                matched.status = "done"
            try:
                await db.commit()
            except Exception:
                logger.exception("assignment update commit failed silently")

        # ★ 唯一推播業主的出口 — system→client milestone_notice is allowed and sends
        if project:
            verb = "完成" if report.mark_completed else "有新進度"
            owner_msg = f"您的案場「{project.name}」{stage} {verb}了,附現場照片 {len(report.photos)} 張。"
            if not report.mark_completed and matched is not None:
                if matched.date_start and matched.date_end and matched.actual_days:
                    pd = (matched.date_end - matched.date_start).days + 1
                    owner_msg += f"(第 {matched.actual_days} 天／預計 {pd} 天)"
            await _notify_owner(db, project, owner_msg)
        await _notify_crew(db, report, f"您回報的「{stage}」已通過 ✅,謝謝!", MessageType.dispatch_order)
        done = "並標記完成" if report.mark_completed else ""
        # 排隊審查:清掉這件,送上下一件。
        if staff.line_user_id:
            await pop_pending_ref(db, staff.line_user_id, "staff_review", str(report.id))
        pname = project.name if project else ""
        out = [line_push.text_msg(f"已通過{done}:【{pname}】{stage}。業主已收到通知。")]
        out += await _next_review_msgs(db, staff)
        return out

    if action == "reject":
        # 先鎖定(防其他 Staff 重複處理),再等原因
        report.status = CrewReportStatus.rejected
        report.reviewed_by_staff_id = staff.id
        report.reviewed_at = datetime.now(timezone.utc)
        await db.commit()
        pname = project.name if project else ""
        if staff.line_user_id:
            # 排隊審查:這件已處理(退回),移出待審;下一件等原因補完再送。
            await pop_pending_ref(db, staff.line_user_id, "staff_review", str(report.id))
            # 排隊制:已有待補原因時,新退回排隊,請先補隊首那筆。
            n = await count_pending(db, staff.line_user_id, "staff_reject")
            await set_pending(db, staff.line_user_id, "staff_reject", str(report.id))
            if n > 0:
                head = await _reject_head_label(db, staff.line_user_id)
                return [line_push.text_msg(
                    f"已退回【{pname}】,原因排入第 {n + 1} 筆。\n請先輸入{head}的退回原因,補完會自動接著問下一筆。"
                )]
        return [line_push.text_msg(f"已退回【{pname}】。請直接輸入退回原因(會轉給工班),例如:防水沒做滿,請補做。")]

    return [line_push.text_msg("未知的操作。")]


async def _reject_head_label(db: AsyncSession, line_user_id: str) -> str:
    """隊首那筆退回的「【案名】工種」標籤,用於提示現在該補哪一筆的原因。"""
    head_ref = await peek_pending(db, line_user_id, "staff_reject")
    if not head_ref:
        return "這筆"
    head = await db.get(CrewReport, head_ref)
    if not head:
        return "這筆"
    proj = await db.get(Project, head.project_id) if head.project_id else None
    ms = await db.get(Milestone, head.milestone_id) if head.milestone_id else None
    stage = f" {ms.name}" if ms else ""
    return f"【{proj.name if proj else '未知案場'}{stage}】"


async def handle_staff_reject_reason(db: AsyncSession, staff: StaffMember, text: str) -> list[dict] | None:
    """若該 Staff 正在補退回原因,處理之(對應隊首那筆);否則回 None 交給其他文字流程。"""
    if not staff.line_user_id:
        return None
    report_id = await pop_pending(db, staff.line_user_id, "staff_reject")
    if not report_id:
        return None
    report = await db.get(CrewReport, report_id)
    if not report:
        return [line_push.text_msg("找不到該回報,原因未送出。")]
    await apply_reject_reason(db, report, text)
    proj = await db.get(Project, report.project_id) if report.project_id else None
    out = [line_push.text_msg(f"已將退回原因轉達工班(【{proj.name if proj else ''}】)。")]
    # 排隊制:還有待補原因 → 接著問下一筆;原因全補完 → 送上下一件待審。
    if await count_pending(db, staff.line_user_id, "staff_reject") > 0:
        head = await _reject_head_label(db, staff.line_user_id)
        out.append(line_push.text_msg(f"📬 請繼續輸入{head}回報的退回原因。"))
    else:
        out += await _next_review_msgs(db, staff)
    return out
