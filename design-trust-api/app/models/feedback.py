"""模組 F — 客戶回饋（Feedback）與保固申請（WarrantyRequest）。"""
import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class Feedback(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "feedback"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    overall_rating: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1-5
    design_consistency: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1-5
    build_quality: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1-5
    communication: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1-5
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    would_recommend: Mapped[bool | None] = mapped_column(nullable=True)


class WarrantyStatus(str, enum.Enum):
    submitted = "submitted"
    assigned = "assigned"
    in_progress = "in_progress"
    closed = "closed"


class WarrantyRequest(UUIDPrimaryKey, Timestamps, Base):
    """保固申請：48hr 回報時限。"""

    __tablename__ = "warranty_requests"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    description: Mapped[str] = mapped_column(Text)
    photos: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    assigned_worker: Mapped[str | None] = mapped_column(String(120), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[WarrantyStatus] = mapped_column(
        Enum(WarrantyStatus, name="warranty_status"), default=WarrantyStatus.submitted
    )
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
