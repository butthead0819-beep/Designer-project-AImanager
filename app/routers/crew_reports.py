"""Review queue: list pending crew reports and approve/reject them via verify_handler."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_staff
from app.database import get_db
from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import Milestone, Project
from app.models.staff import StaffMember
from app.services import line_push
from app.services import verify_handler
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

router = APIRouter(prefix="/api", tags=["crew-reports"])


class ApproveBody(BaseModel):
    complete: bool = False
    staff_id: str | None = None


class RejectBody(BaseModel):
    reason: str
    staff_id: str | None = None


async def _resolve_reviewer(
    db: AsyncSession,
    staff: StaffMember | None,
    staff_id: str | None,
) -> StaffMember:
    if staff is not None:
        return staff
    if staff_id:
        try:
            sid = uuid.UUID(staff_id)
        except ValueError:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"staff_id 格式無效: {staff_id!r}",
            )
        row = await db.get(StaffMember, sid)
        if row and row.active:
            return row
    raise HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        "無法確認審核者身分：請提供有效的 staff_id 或登入後操作",
    )


@router.get("/crew-reports")
async def list_crew_reports(
    status: str = "pending_review",
    project_id: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    try:
        filter_status = CrewReportStatus(status)
    except ValueError:
        raise HTTPException(400, f"未知的 status: {status!r}")

    stmt = (
        select(CrewReport, Project, Crew, Milestone)
        .outerjoin(Project, CrewReport.project_id == Project.id)
        .outerjoin(Crew, CrewReport.crew_id == Crew.id)
        .outerjoin(Milestone, CrewReport.milestone_id == Milestone.id)
        .where(CrewReport.status == filter_status)
        .order_by(CrewReport.created_at)
    )
    if project_id:
        try:
            pid = uuid.UUID(project_id)
        except ValueError:
            raise HTTPException(400, f"project_id 格式無效: {project_id!r}")
        stmt = stmt.where(CrewReport.project_id == pid)

    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": str(r.id),
            "project_name": p.name if p else None,
            "crew_name": c.name if c else None,
            "milestone_name": m.name if m else None,
            "photos": r.photos,
            "status": r.status.value,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "note": r.note,
        }
        for r, p, c, m in rows
    ]


@router.post("/crew-reports/{report_id}/approve")
async def approve_report(
    report_id: str,
    body: ApproveBody,
    db: AsyncSession = Depends(get_db),
    staff: StaffMember | None = Depends(current_staff),
):
    reviewer = await _resolve_reviewer(db, staff, body.staff_id)
    action = "approve_complete" if body.complete else "approve"
    await verify_handler.handle_verify_postback(db, reviewer, action, report_id)
    report = await db.get(CrewReport, uuid.UUID(report_id))
    if not report:
        raise HTTPException(404, "回報不存在")
    return {
        "id": str(report.id),
        "status": report.status.value,
        "mark_completed": report.mark_completed,
        "reviewed_by_staff_id": str(report.reviewed_by_staff_id) if report.reviewed_by_staff_id else None,
    }


@router.post("/crew-reports/{report_id}/reject")
async def reject_report(
    report_id: str,
    body: RejectBody,
    db: AsyncSession = Depends(get_db),
    staff: StaffMember | None = Depends(current_staff),
):
    reviewer = await _resolve_reviewer(db, staff, body.staff_id)
    await verify_handler.handle_verify_postback(db, reviewer, "reject", report_id)

    if reviewer.line_user_id:
        # Reviewer has a Line binding: handle_verify_postback set a pending row for them.
        # Consume it and notify crew via the same handle_staff_reject_reason path.
        await verify_handler.handle_staff_reject_reason(db, reviewer, body.reason)
    else:
        # No Line binding: set reject_reason and dispatch reject_notice directly.
        report = await db.get(CrewReport, uuid.UUID(report_id))
        if report:
            report.reject_reason = body.reason.strip()
            await db.commit()
            crew = await db.get(Crew, report.crew_id)
            milestone_name = ""
            if report.milestone_id:
                m = await db.get(Milestone, report.milestone_id)
                milestone_name = m.name if m else ""
            if crew and crew.line_user_id:
                await dispatch(
                    Role.contractor,
                    Role.crew,
                    MessageType.reject_notice,
                    [line_push.text_msg(
                        f"您回報的「{milestone_name}」被退回:{body.reason.strip()}\n請補拍/處理後重新傳照片。"
                    )],
                    to=crew.line_user_id,
                )

    report = await db.get(CrewReport, uuid.UUID(report_id))
    if not report:
        raise HTTPException(404, "回報不存在")
    return {
        "id": str(report.id),
        "status": report.status.value,
        "reject_reason": report.reject_reason,
    }
