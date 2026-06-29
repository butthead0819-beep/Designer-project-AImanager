"""成本 / 變更單 / 請款收款 — /api/projects/{id}/costs。

整個 router 需登入(require_user)。財務性異動(建立/送出變更單、建立/更新請款)
再加 require_role(contractor) 角色閘門:設計師(designer)看得到、改不了。
demo / 未對應 staff 的帳號一律放行(回溯相容,見 auth.require_role)。
"""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_role, require_user
from app.database import get_db
from app.models.cost import (
    ChangeOrder,
    ChangeOrderStatus,
    CostItem,
    Payment,
    PaymentStatus,
)
from app.models.staff import StaffRole
from app.schemas.cost import (
    ChangeOrderCreate,
    ChangeOrderOut,
    CostItemCreate,
    CostItemOut,
    PaymentCreate,
    PaymentOut,
    PaymentUpdate,
)
from app.services import push_notify

router = APIRouter(
    prefix="/api/projects/{project_id}/costs",
    tags=["costs"],
    dependencies=[Depends(require_user)],
)
# 財務異動角色閘門（設計師唯讀）
_finance = [Depends(require_role(StaffRole.contractor))]


# --- Cost items ---
@router.get("/items", response_model=list[CostItemOut])
async def list_cost_items(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(CostItem).where(CostItem.project_id == project_id))
    return result.scalars().all()


@router.post(
    "/items", response_model=CostItemOut, status_code=status.HTTP_201_CREATED, dependencies=_finance
)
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


@router.post(
    "/change-orders",
    response_model=ChangeOrderOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=_finance,
)
async def create_change_order(
    project_id: uuid.UUID, payload: ChangeOrderCreate, db: AsyncSession = Depends(get_db)
):
    """建立變更單（draft）；送出給業主時改為 pending_client 並推播。"""
    order = ChangeOrder(project_id=project_id, **payload.model_dump())
    db.add(order)
    await db.commit()
    await db.refresh(order)
    return order


@router.post("/change-orders/{order_id}/send", response_model=ChangeOrderOut, dependencies=_finance)
async def send_change_order(
    project_id: uuid.UUID, order_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    order = await db.get(ChangeOrder, order_id)
    if not order or order.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change order not found")
    order.status = ChangeOrderStatus.pending_client
    await db.commit()
    await db.refresh(order)
    await push_notify.on_change_order_created(db, order)  # 真實推播業主（附 track 連結）
    return order


@router.post(
    "/change-orders/{order_id}/approve", response_model=ChangeOrderOut, dependencies=_finance
)
async def approve_change_order(
    project_id: uuid.UUID, order_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    """（後台代為）業主確認：approved，並把金額累加到 budget_committed。"""
    return await approve_change_order_core(db, project_id, order_id)


async def approve_change_order_core(
    db: AsyncSession, project_id: uuid.UUID, order_id: uuid.UUID
) -> ChangeOrder:
    """共用核准邏輯（後台 / 業主 track 端皆呼叫此函式）。"""
    from app.models.project import Project

    order = await db.get(ChangeOrder, order_id)
    if not order or order.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change order not found")
    if order.status != ChangeOrderStatus.approved:
        order.status = ChangeOrderStatus.approved
        project = await db.get(Project, project_id)
        if project:
            project.budget_committed = float(project.budget_committed or 0) + float(order.amount or 0)
    await db.commit()
    await db.refresh(order)
    return order


# --- Payments（請款 / 收款）---
@router.get("/payments", response_model=list[PaymentOut])
async def list_payments(project_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Payment).where(Payment.project_id == project_id).order_by(Payment.sort_order)
    )
    return result.scalars().all()


@router.post(
    "/payments", response_model=PaymentOut, status_code=status.HTTP_201_CREATED, dependencies=_finance
)
async def create_payment(
    project_id: uuid.UUID, payload: PaymentCreate, db: AsyncSession = Depends(get_db)
):
    payment = Payment(project_id=project_id, **payload.model_dump())
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment


@router.patch("/payments/{payment_id}", response_model=PaymentOut, dependencies=_finance)
async def update_payment(
    project_id: uuid.UUID,
    payment_id: uuid.UUID,
    payload: PaymentUpdate,
    db: AsyncSession = Depends(get_db),
):
    """更新期款；切換 status 時自動補請款日 / 收款日。"""
    payment = await db.get(Payment, payment_id)
    if not payment or payment.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    data = payload.model_dump(exclude_unset=True)
    new_status = data.get("status")
    if new_status == PaymentStatus.issued and payment.issued_date is None:
        payment.issued_date = date.today()
    if new_status == PaymentStatus.paid and payment.paid_date is None:
        payment.paid_date = date.today()
    for field, value in data.items():
        setattr(payment, field, value)
    await db.commit()
    await db.refresh(payment)
    return payment


@router.delete(
    "/payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=_finance
)
async def delete_payment(
    project_id: uuid.UUID, payment_id: uuid.UUID, db: AsyncSession = Depends(get_db)
):
    payment = await db.get(Payment, payment_id)
    if not payment or payment.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    await db.delete(payment)
    await db.commit()
