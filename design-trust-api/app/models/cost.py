"""模組 C — 成本追蹤：CostItem、ChangeOrder、Payment。"""
import enum
import uuid
from datetime import date

from sqlalchemy import Date, Enum, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class CostItem(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "cost_items"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    estimated_amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    actual_amount: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)

    @property
    def variance(self) -> float | None:
        if self.actual_amount is None:
            return None
        return float(self.actual_amount) - float(self.estimated_amount)


class ChangeOrderStatus(str, enum.Enum):
    draft = "draft"
    pending_client = "pending_client"
    approved = "approved"
    executed = "executed"
    rejected = "rejected"


class ChangeOrder(UUIDPrimaryKey, Timestamps, Base):
    """變更單：draft → pending_client → approved → executed / rejected。"""

    __tablename__ = "change_orders"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(160))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    diagram_url: Mapped[str | None] = mapped_column(String(500), nullable=True)  # 圖示 R2 URL
    amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[ChangeOrderStatus] = mapped_column(
        Enum(ChangeOrderStatus, name="change_order_status"), default=ChangeOrderStatus.draft
    )


class PaymentStatus(str, enum.Enum):
    pending = "pending"  # 草稿（尚未請款）
    issued = "issued"    # 已開立請款單、待業主付款
    paid = "paid"        # 已收款


class Payment(UUIDPrimaryKey, Timestamps, Base):
    """請款 / 收款（期款）。pending → issued（請款）→ paid（收款）。"""

    __tablename__ = "payments"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    phase: Mapped[str] = mapped_column(String(80))  # 期別，例：頭期/二期/尾款
    amount: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status"),
        default=PaymentStatus.pending,
        server_default=PaymentStatus.pending.value,
    )
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)     # 應付款日
    issued_date: Mapped[date | None] = mapped_column(Date, nullable=True)  # 開立請款日
    paid_date: Mapped[date | None] = mapped_column(Date, nullable=True)    # 實收款日
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(default=0, server_default="0")
