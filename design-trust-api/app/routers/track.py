"""業主追蹤頁（公開唯讀 + 變更單確認）— /track/{token}。

token 即授權，不需登入。回傳里程碑時間軸、建材清冊、待確認變更單、期款狀態。
業主可用 token 直接核准 / 退回變更單（資訊緩衝層的業主出口）。
"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.cost import ChangeOrder, ChangeOrderStatus, Payment
from app.models.material import Material
from app.models.project import CrewAssignment, Milestone, Project
from app.routers.costs import approve_change_order_core
from app.schemas.cost import ChangeOrderOut, PaymentOut
from app.schemas.material import MaterialOut
from app.schemas.project import MilestoneOut, ProjectOut
from app.services.dashboard import project_progress

router = APIRouter(prefix="/track", tags=["track"])


class TrackOut(BaseModel):
    project: ProjectOut
    milestones: list[MilestoneOut]
    materials: list[MaterialOut]
    change_orders: list[ChangeOrderOut]  # 待業主確認 + 歷史
    payments: list[PaymentOut]
    completion_pct: int  # 業主完成度(整案,依施工日數)


async def _project_by_token(token: uuid.UUID, db: AsyncSession) -> Project:
    result = await db.execute(select(Project).where(Project.line_track_token == token))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invalid track token")
    return project


@router.get("/{token}", response_model=TrackOut)
async def get_track(token: uuid.UUID, db: AsyncSession = Depends(get_db)):
    project = await _project_by_token(token, db)

    ms = await db.execute(
        select(Milestone).where(Milestone.project_id == project.id).order_by(Milestone.sort_order)
    )
    mats = await db.execute(select(Material).where(Material.project_id == project.id))
    cos = await db.execute(
        select(ChangeOrder)
        .where(ChangeOrder.project_id == project.id)
        .order_by(ChangeOrder.created_at.desc())
    )
    pays = await db.execute(
        select(Payment).where(Payment.project_id == project.id).order_by(Payment.sort_order)
    )
    assigns = (
        await db.execute(select(CrewAssignment).where(CrewAssignment.project_id == project.id))
    ).scalars().all()
    progress = project_progress(assigns, date.today())
    return TrackOut(
        project=project,
        milestones=ms.scalars().all(),
        materials=mats.scalars().all(),
        change_orders=cos.scalars().all(),
        payments=pays.scalars().all(),
        completion_pct=progress["completion_pct"],
    )


async def _pending_order(
    token: uuid.UUID, order_id: uuid.UUID, db: AsyncSession
) -> tuple[Project, ChangeOrder]:
    project = await _project_by_token(token, db)
    order = await db.get(ChangeOrder, order_id)
    if not order or order.project_id != project.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change order not found")
    if order.status != ChangeOrderStatus.pending_client:
        raise HTTPException(status.HTTP_409_CONFLICT, "此變更單已處理過")
    return project, order


@router.post("/{token}/change-orders/{order_id}/approve", response_model=ChangeOrderOut)
async def client_approve_change_order(
    token: uuid.UUID, order_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    """業主用 token 確認變更單 → approved + 累加 budget_committed。"""
    project, _ = await _pending_order(token, order_id, db)
    return await approve_change_order_core(db, project.id, order_id)


@router.post("/{token}/change-orders/{order_id}/reject", response_model=ChangeOrderOut)
async def client_reject_change_order(
    token: uuid.UUID, order_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    """業主用 token 退回變更單。"""
    _, order = await _pending_order(token, order_id, db)
    order.status = ChangeOrderStatus.rejected
    await db.commit()
    await db.refresh(order)
    return order
