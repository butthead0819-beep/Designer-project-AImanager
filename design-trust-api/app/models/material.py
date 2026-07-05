"""模組 E — 建材清冊（Material）。"""
import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class Material(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "materials"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("milestones.id", ondelete="SET NULL"), nullable=True
    )
    category: Mapped[str] = mapped_column(String(60))  # 地板/牆磚/油漆/系統傢具/燈具…
    brand: Mapped[str | None] = mapped_column(String(120), nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    color_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    supplier: Mapped[str | None] = mapped_column(String(120), nullable=True)
    unit_price: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    qty: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # 設計師關心：工廠交期；統包關心：安裝狀態
    expected_delivery: Mapped[date | None] = mapped_column(Date, nullable=True)
    install_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending"
    )  # pending/installed
