"""建材清冊 — /api/projects/{id}/materials。"""
import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.material import Material
from app.schemas.material import MaterialCreate, MaterialOut

router = APIRouter(prefix="/api/projects/{project_id}/materials", tags=["materials"])


@router.get("", response_model=list[MaterialOut])
async def list_materials(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Material).where(Material.project_id == project_id))
    return result.scalars().all()


@router.post("", response_model=MaterialOut, status_code=status.HTTP_201_CREATED)
async def create_material(
    project_id: uuid.UUID, payload: MaterialCreate, db: AsyncSession = Depends(get_db)
):
    material = Material(project_id=project_id, **payload.model_dump())
    db.add(material)
    await db.commit()
    await db.refresh(material)
    return material
