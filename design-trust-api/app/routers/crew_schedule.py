"""統包排程編輯:工班派工的建立/修改/刪除 + 改動時自動撞期檢查與通知。"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.crew import Crew
from app.models.project import CrewAssignment, Project
from app.models.staff import StaffMember, StaffRole
from app.services import line_push
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

router = APIRouter(prefix="/api", tags=["schedule"])


class AssignmentIn(BaseModel):
    crew_id: uuid.UUID | None = None
    crew_name: str | None = None
    category: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    status: str = "scheduled"
    actual_days: int | None = None


class AssignmentPatch(BaseModel):
    crew_id: uuid.UUID | None = None
    crew_name: str | None = None
    category: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    status: str | None = None
    actual_days: int | None = None


def _out(a: CrewAssignment, conflicts: list[dict]) -> dict:
    return {
        "id": str(a.id), "crew_id": str(a.crew_id) if a.crew_id else None,
        "crew_name": a.crew_name, "category": a.category,
        "date_start": a.date_start, "date_end": a.date_end,
        "status": a.status, "actual_days": a.actual_days,
        "conflict": bool(conflicts), "conflict_with": conflicts,
    }


async def _conflicts_for(db: AsyncSession, a: CrewAssignment) -> list[dict]:
    """這筆派工是否與同工班其他派工日期重疊(跨案)。"""
    if not (a.crew_id and a.date_start and a.date_end):
        return []
    rows = (
        await db.execute(
            select(CrewAssignment, Project.name)
            .join(Project, CrewAssignment.project_id == Project.id)
            .where(CrewAssignment.crew_id == a.crew_id, CrewAssignment.id != a.id)
        )
    ).all()
    out = []
    for other, pname in rows:
        if other.date_start and other.date_end and a.date_start <= other.date_end and other.date_start <= a.date_end:
            out.append({
                "with_project": pname,
                "overlap_start": max(a.date_start, other.date_start),
                "overlap_end": min(a.date_end, other.date_end),
            })
    return out


async def _notify_contractors_conflict(db: AsyncSession, a: CrewAssignment, conflicts: list[dict]) -> None:
    project = await db.get(Project, a.project_id)
    pname = project.name if project else "某案"
    detail = "、".join(f"{c['with_project']}({c['overlap_start']}~{c['overlap_end']})" for c in conflicts)
    msg = f"⚠ 排程撞期:{a.crew_name} 在 {pname} 的派工與 {detail} 重疊,請調整。"
    staff = (
        await db.execute(
            select(StaffMember).where(StaffMember.active.is_(True), StaffMember.line_user_id.isnot(None))
        )
    ).scalars().all()
    for s in (x for x in staff if x.role == StaffRole.contractor) or staff:
        await dispatch(Role.system, Role.contractor, MessageType.schedule_conflict, [line_push.text_msg(msg)], to=s.line_user_id)


@router.get("/crews")
async def list_crews(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Crew).where(Crew.active.is_(True)))).scalars().all()
    return [{"id": str(c.id), "name": c.name, "category": c.category} for c in rows]


@router.get("/projects/{project_id}/crew-assignments")
async def list_assignments(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(CrewAssignment).where(CrewAssignment.project_id == project_id).order_by(CrewAssignment.date_start)
        )
    ).scalars().all()
    return [_out(a, await _conflicts_for(db, a)) for a in rows]


async def _resolve_crew_name(db: AsyncSession, payload) -> str | None:
    if payload.crew_id:
        crew = await db.get(Crew, payload.crew_id)
        if crew:
            return crew.name
    return payload.crew_name


@router.post("/projects/{project_id}/crew-assignments", status_code=status.HTTP_201_CREATED)
async def create_assignment(project_id: uuid.UUID, payload: AssignmentIn, db: AsyncSession = Depends(get_db)):
    name = await _resolve_crew_name(db, payload) or "工班"
    a = CrewAssignment(
        project_id=project_id, crew_id=payload.crew_id, crew_name=name,
        category=payload.category, date_start=payload.date_start, date_end=payload.date_end,
        status=payload.status, actual_days=payload.actual_days,
    )
    db.add(a)
    await db.commit()
    await db.refresh(a)
    conflicts = await _conflicts_for(db, a)
    if conflicts:
        await _notify_contractors_conflict(db, a, conflicts)
    return _out(a, conflicts)


@router.patch("/crew-assignments/{aid}")
async def update_assignment(aid: uuid.UUID, payload: AssignmentPatch, db: AsyncSession = Depends(get_db)):
    a = await db.get(CrewAssignment, aid)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignment not found")
    data = payload.model_dump(exclude_unset=True)
    if "crew_id" in data and data["crew_id"]:
        crew = await db.get(Crew, data["crew_id"])
        if crew and not data.get("crew_name"):
            a.crew_name = crew.name
    for k, v in data.items():
        setattr(a, k, v)
    await db.commit()
    await db.refresh(a)
    conflicts = await _conflicts_for(db, a)
    if conflicts:
        await _notify_contractors_conflict(db, a, conflicts)
    return _out(a, conflicts)


@router.delete("/crew-assignments/{aid}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(aid: uuid.UUID, db: AsyncSession = Depends(get_db)):
    a = await db.get(CrewAssignment, aid)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignment not found")
    await db.delete(a)
    await db.commit()
