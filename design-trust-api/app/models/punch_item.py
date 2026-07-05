"""模組 — 缺失 / 驗收清單（PunchItem）。

完工驗收時逐項記錄缺失：位置、工種、嚴重度、缺失照 → 指派工班改善 →
改善後照片 → 統包/設計師驗證關閉。對齊「設計誠信」品牌的收尾把關。
狀態流:open → in_progress → fixed → verified（或 wontfix）。
"""
import enum
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class PunchSeverity(str, enum.Enum):
    low = "low"        # 輕微
    medium = "medium"  # 一般
    high = "high"      # 嚴重（影響交屋）


class PunchStatus(str, enum.Enum):
    open = "open"                # 待處理
    in_progress = "in_progress"  # 改善中
    fixed = "fixed"              # 工班回報已改善（待驗證）
    verified = "verified"        # 驗證通過、關閉
    wontfix = "wontfix"          # 不處理（協議保留）


class PunchItem(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "punch_items"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("milestones.id", ondelete="SET NULL"), nullable=True
    )
    crew_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("crews.id", ondelete="SET NULL"), index=True, nullable=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)  # 主臥/廚房…
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)   # 工種
    severity: Mapped[PunchSeverity] = mapped_column(
        Enum(PunchSeverity, name="punch_severity"),
        default=PunchSeverity.medium,
        server_default=PunchSeverity.medium.value,
    )
    status: Mapped[PunchStatus] = mapped_column(
        Enum(PunchStatus, name="punch_status"),
        default=PunchStatus.open,
        server_default=PunchStatus.open.value,
        index=True,
    )
    photos: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)       # 缺失照
    fix_photos: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)   # 改善後照
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("staff_members.id"), nullable=True
    )
