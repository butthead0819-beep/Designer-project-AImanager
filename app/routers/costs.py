"""成本 / 變更單 / 付款 — /api/projects/{id}/costs。"""
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.cost import ChangeOrder, ChangeOrderStatus, CostItem, Payment
from app.schemas.cost import (
    ChangeOrderCreate,
    ChangeOrderOut,
    CostItemCreate,
    CostItemOut,
    PaymentCreate,
    PaymentOut,
)
from app.services import push_notify

router = APIRouter(prefix="/api/projects/{project_id}/costs", tags=["costs"])


# --- Cost items ---
@router.get("/items", response_model=list[CostItemOut])
async def list_cost_items(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(CostItem).where(CostItem.project_id == project_id))
    return result.scalars().all()


@router.post("/items", response_model=CostItemOut, status_code=status.HTTP_201_CREATED)
async def create_cost_item(
    project_id: uuid.UUID, payload: CostItemCreate, db: AsyncSession = Depends(get_db)
):
    item = CostItem(project_id=project_id, **payload.model_dump())
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


# --- Change orders ---
@router.get("/change-orders", response_model=list[ChangeOrderOut])
async def list_change_orders(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(ChangeOrder).where(ChangeOrder.project_id == project_id))
    return result.scalars().all()


@router.post("/change-orders", response_model=ChangeOrderOut, status_code=status.HTTP_201_CREATED)
async def create_change_order(
    project_id: uuid.UUID, payload: ChangeOrderCreate, db: AsyncSession = Depends(get_db)
):
    """建立變更單（draft），送出給業主時改為 pending_client 並推播。"""
    order = ChangeOrder(project_id=project_id, **payload.model_dump())
    db.add(order)
    await db.commit()
    await db.refresh(order)
    return order


@router.post("/change-orders/{order_id}/send", response_model=ChangeOrderOut)
async def send_change_order(
    project_id: uuid.UUID, order_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    order = await db.get(ChangeOrder, order_id)
    if not order or order.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change order not found")
    order.status = ChangeOrderStatus.pending_client
    await db.commit()
    await db.refresh(order)
    await push_notify.on_change_order_created(db, order)
    return order


@router.post("/change-orders/{order_id}/approve", response_model=ChangeOrderOut)
async def approve_change_order(
    project_id: uuid.UUID, order_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    """業主確認後動工：approved，並累加 budget_committed。"""
    order = await db.get(ChangeOrder, order_id)
    if not order or order.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change order not found")
    order.status = ChangeOrderStatus.approved
    await db.commit()
    await db.refresh(order)
    return order


# --- Payments ---
@router.get("/payments", response_model=list[PaymentOut])
async def list_payments(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Payment).where(Payment.project_id == project_id))
    return result.scalars().all()


@router.post("/payments", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
async def create_payment(
    project_id: uuid.UUID, payload: PaymentCreate, db: AsyncSession = Depends(get_db)
):
    payment = Payment(project_id=project_id, **payload.model_dump())
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment
