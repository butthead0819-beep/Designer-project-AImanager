"""里程碑 — /api/projects/{id}/milestones（含完成打卡 + 照片上傳）。"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.project import Milestone, Project
from app.schemas.project import MilestoneCreate, MilestoneOut, MilestoneUpdate
from app.services import push_notify, r2_client

router = APIRouter(prefix="/api/projects/{project_id}/milestones", tags=["milestones"])


async def _get_project(project_id: uuid.UUID, db: AsyncSession) -> Project:
    project = await db.get(Project, project_id)
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


@router.get("", response_model=list[MilestoneOut])
async def list_milestones(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Milestone).where(Milestone.project_id == project_id).order_by(Milestone.sort_order)
    )
    return result.scalars().all()


@router.post("", response_model=MilestoneOut, status_code=status.HTTP_201_CREATED)
async def create_milestone(
    project_id: uuid.UUID, payload: MilestoneCreate, db: AsyncSession = Depends(get_db)
):
    await _get_project(project_id, db)
    milestone = Milestone(project_id=project_id, **payload.model_dump())
    db.add(milestone)
    await db.commit()
    await db.refresh(milestone)
    return milestone


@router.patch("/{milestone_id}", response_model=MilestoneOut)
async def update_milestone(
    project_id: uuid.UUID,
    milestone_id: uuid.UUID,
    payload: MilestoneUpdate,
    db: AsyncSession = Depends(get_db),
):
    milestone = await db.get(Milestone, milestone_id)
    if not milestone or milestone.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Milestone not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(milestone, field, value)
    await db.commit()
    await db.refresh(milestone)
    return milestone


@router.post("/{milestone_id}/complete", response_model=MilestoneOut)
async def complete_milestone(
    project_id: uuid.UUID, milestone_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    """工班完成打卡：標記完成日並觸發 Line 主動推播。"""
    milestone = await db.get(Milestone, milestone_id)
    if not milestone or milestone.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Milestone not found")
    milestone.actual_date = date.today()
    await db.commit()
    await db.refresh(milestone)
    # 主動推播：「[案場名] 的 [階段名] 完成了！」
    await push_notify.on_milestone_completed(db, milestone)
    return milestone


@router.post("/{milestone_id}/photos", response_model=MilestoneOut)
async def upload_photo(
    project_id: uuid.UUID,
    milestone_id: uuid.UUID,
    file: UploadFile,
    db: AsyncSession = Depends(get_db),
):
    """上傳現場照片到 R2，URL 附加到 milestone.photos。"""
    milestone = await db.get(Milestone, milestone_id)
    if not milestone or milestone.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Milestone not found")
    key = f"projects/{project_id}/milestones/{milestone_id}/{uuid.uuid4()}-{file.filename}"
    url = await r2_client.upload_fileobj(file.file, key, content_type=file.content_type)
    milestone.photos = [*milestone.photos, url]
    await db.commit()
    await db.refresh(milestone)
    return milestone
