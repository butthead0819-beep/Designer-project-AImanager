"""缺失 / 驗收清單 — /api/projects/{id}/punch-items。

狀態流:open → in_progress → fixed → verified（或 wontfix）。
status 改成 fixed 時自動蓋 fixed_at；改成 verified 時自動蓋 verified_at。
指派工班(crew_id)且工班已綁 Line 時，建立/重指派會推播該工班。
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_user
from app.database import get_db
from app.models.crew import Crew
from app.models.project import Project
from app.models.punch_item import PunchItem, PunchStatus
from app.schemas.punch_item import PunchItemCreate, PunchItemOut, PunchItemUpdate
from app.services import line_push
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

router = APIRouter(
    prefix="/api/projects/{project_id}/punch-items",
    tags=["punch-items"],
    dependencies=[Depends(require_user)],
)


async def _notify_crew(db: AsyncSession, item: PunchItem, project: Project) -> None:
    if not item.crew_id:
        return
    crew = await db.get(Crew, item.crew_id)
    if crew and crew.line_user_id:
        loc = f"（{item.location}）" if item.location else ""
        await dispatch(
            Role.system, Role.crew, MessageType.punch_notice,
            [line_push.text_msg(f"🔧 {project.name} 有一項待改善缺失{loc}:{item.title}\n請改善後在現場拍照回報。")],
            to=crew.line_user_id,
        )


@router.get("", response_model=list[PunchItemOut])
async def list_punch_items(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    rows = await db.execute(
        select(PunchItem)
        .where(PunchItem.project_id == project_id)
        .order_by(PunchItem.status, PunchItem.created_at.desc())
    )
    return rows.scalars().all()


@router.post("", response_model=PunchItemOut, status_code=status.HTTP_201_CREATED)
async def create_punch_item(
    project_id: uuid.UUID, payload: PunchItemCreate, db: AsyncSession = Depends(get_db)
):
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    item = PunchItem(project_id=project_id, **payload.model_dump())
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await _notify_crew(db, item, project)
    return item


@router.patch("/{item_id}", response_model=PunchItemOut)
async def update_punch_item(
    project_id: uuid.UUID,
    item_id: uuid.UUID,
    payload: PunchItemUpdate,
    db: AsyncSession = Depends(get_db),
):
    item = await db.get(PunchItem, item_id)
    if not item or item.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Punch item not found")
    data = payload.model_dump(exclude_unset=True)
    prev_crew = item.crew_id
    new_status = data.get("status")
    now = datetime.now(timezone.utc)
    if new_status == PunchStatus.fixed and item.fixed_at is None:
        item.fixed_at = now
    if new_status == PunchStatus.verified and item.verified_at is None:
        item.verified_at = now
    for field, value in data.items():
        setattr(item, field, value)
    await db.commit()
    await db.refresh(item)
    # 改派新工班 → 通知
    if item.crew_id and item.crew_id != prev_crew:
        project = await db.get(Project, project_id)
        if project:
            await _notify_crew(db, item, project)
    return item


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_punch_item(
    project_id: uuid.UUID, item_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    item = await db.get(PunchItem, item_id)
    if not item or item.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Punch item not found")
    await db.delete(item)
    await db.commit()
