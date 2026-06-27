"""業主追蹤頁（公開唯讀）— GET /track/{token}。

token 即授權，不需登入。回傳里程碑時間軸 + 建材清冊。
"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.material import Material
from app.models.project import CrewAssignment, Milestone, Project
from app.schemas.material import MaterialOut
from app.schemas.project import MilestoneOut, ProjectOut
from app.services.dashboard import project_progress

router = APIRouter(prefix="/track", tags=["track"])


class TrackOut(BaseModel):
    project: ProjectOut
    milestones: list[MilestoneOut]
    materials: list[MaterialOut]
    completion_pct: int  # 業主完成度(整案,依施工日數)


@router.get("/{token}", response_model=TrackOut)
async def get_track(token: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Project).where(Project.line_track_token == token))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid track token")

    ms = await db.execute(
        select(Milestone).where(Milestone.project_id == project.id).order_by(Milestone.sort_order)
    )
    mats = await db.execute(select(Material).where(Material.project_id == project.id))
    assigns = (
        await db.execute(select(CrewAssignment).where(CrewAssignment.project_id == project.id))
    ).scalars().all()
    progress = project_progress(assigns, date.today())
    return TrackOut(
        project=project,
        milestones=ms.scalars().all(),
        materials=mats.scalars().all(),
        completion_pct=progress["completion_pct"],
    )
