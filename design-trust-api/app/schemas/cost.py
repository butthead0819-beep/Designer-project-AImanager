"""Cost / ChangeOrder / Payment schemas。"""
import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict

from app.models.cost import ChangeOrderStatus, PaymentStatus


class CostItemCreate(BaseModel):
    name: str
    estimated_amount: float = 0
    actual_amount: float | None = None


class CostItemOut(CostItemCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    variance: float | None = None


class ChangeOrderCreate(BaseModel):
    title: str
    reason: str | None = None
    diagram_url: str | None = None
    amount: float = 0


class ChangeOrderOut(ChangeOrderCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    status: ChangeOrderStatus


class PaymentCreate(BaseModel):
    phase: str
    amount: float = 0
    due_date: date | None = None
    note: str | None = None
    sort_order: int = 0


class PaymentUpdate(BaseModel):
    phase: str | None = None
    amount: float | None = None
    status: PaymentStatus | None = None
    due_date: date | None = None
    issued_date: date | None = None
    paid_date: date | None = None
    note: str | None = None
    sort_order: int | None = None


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    phase: str
    amount: float
    status: PaymentStatus
    due_date: date | None
    issued_date: date | None
    paid_date: date | None
    note: str | None
    sort_order: int
