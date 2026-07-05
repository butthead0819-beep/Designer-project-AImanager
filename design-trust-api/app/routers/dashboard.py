"""後台營運:跨案 dashboard + 內部成員(staff)管理 + 案場人員指派。"""
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.services import dashboard as dash
from app.services import line_push
from app.services import reminders as rem
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
async def get_dashboard(db: AsyncSession = Depends(get_db)):
    return await dash.build_dashboard(db)


@router.post("/run-reminders")
async def run_reminders(db: AsyncSession = Depends(get_db)):
    """手動立即執行每日提醒(逾期/撞期/隔天派工),回傳統計與預覽。"""
    return await rem.send_reminders(db)


@router.post("/notify-conflicts")
async def notify_conflicts(db: AsyncSession = Depends(get_db)):
    """把目前的工班撞期清單推播給已綁 Line 的統包(設計師備援)。"""
    conflicts = await dash.find_conflicts(db)
    if not conflicts:
        return {"conflicts": 0, "notified": 0}
    lines = ["⚠ 工班撞期提醒,請調整排程:"]
    for c in conflicts:
        ps = " / ".join(a["project_name"] for a in c["assignments"])
        lines.append(f"• {c['crew_name']} {c['overlap_start']}~{c['overlap_end']}：{ps}")
    msg = "\n".join(lines)

    staff = (
        await db.execute(
            select(StaffMember).where(
                StaffMember.active.is_(True), StaffMember.line_user_id.isnot(None)
            )
        )
    ).scalars().all()
    # 優先統包,沒有統包綁定時退而通知所有已綁 Line 的內部成員
    targets = [s for s in staff if s.role == StaffRole.contractor] or staff
    for s in targets:
        await dispatch(Role.system, Role.contractor, MessageType.schedule_conflict, [line_push.text_msg(msg)], to=s.line_user_id)
    return {"conflicts": len(conflicts), "notified": len(targets)}


@router.get("/gantt")
async def get_gantt(db: AsyncSession = Depends(get_db)):
    return await dash.build_gantt(db)


# ---- 內部成員 ----
class StaffCreate(BaseModel):
    name: str
    role: StaffRole
    line_user_id: str | None = None
    email: str | None = None


@router.get("/staff")
async def list_staff(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(StaffMember).where(StaffMember.active.is_(True)))).scalars().all()
    return [
        {"id": str(s.id), "name": s.name, "role": s.role.value, "bound": bool(s.line_user_id)}
        for s in rows
    ]


@router.post("/staff", status_code=status.HTTP_201_CREATED)
async def create_staff(payload: StaffCreate, db: AsyncSession = Depends(get_db)):
    staff = StaffMember(**payload.model_dump())
    db.add(staff)
    await db.commit()
    await db.refresh(staff)
    return {"id": str(staff.id), "name": staff.name, "role": staff.role.value}


# ---- 案場人員指派 ----
class AssignStaff(BaseModel):
    staff_id: uuid.UUID
    role: StaffRole


@router.get("/projects/{project_id}/staff")
async def list_project_staff(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(ProjectStaff, StaffMember)
            .join(StaffMember, ProjectStaff.staff_id == StaffMember.id)
            .where(ProjectStaff.project_id == project_id)
        )
    ).all()
    return [
        {"id": str(ps.id), "staff_id": str(s.id), "name": s.name, "role": ps.role.value}
        for ps, s in rows
    ]


@router.post("/projects/{project_id}/staff", status_code=status.HTTP_201_CREATED)
async def assign_staff(
    project_id: uuid.UUID, payload: AssignStaff, db: AsyncSession = Depends(get_db)
):
    existing = (
        await db.execute(
            select(ProjectStaff).where(
                ProjectStaff.project_id == project_id,
                ProjectStaff.staff_id == payload.staff_id,
                ProjectStaff.role == payload.role,
            )
        )
    ).scalar_one_or_none()
    if existing:
        return {"id": str(existing.id), "note": "already assigned"}
    ps = ProjectStaff(project_id=project_id, staff_id=payload.staff_id, role=payload.role)
    db.add(ps)
    await db.commit()
    await db.refresh(ps)
    return {"id": str(ps.id)}


@router.delete("/projects/{project_id}/staff/{ps_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unassign_staff(project_id: uuid.UUID, ps_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    ps = await db.get(ProjectStaff, ps_id)
    if not ps or ps.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignment not found")
    await db.delete(ps)
    await db.commit()
