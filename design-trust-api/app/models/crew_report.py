"""工班回報（CrewReport）— 待驗證暫存區;統包/設計師通過才上架到里程碑。"""
import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class CrewReportStatus(str, enum.Enum):
    awaiting_project = "awaiting_project"  # 多案待工班選案場
    pending_review = "pending_review"      # 待統包/設計師驗證
    approved = "approved"                  # 已上架
    rejected = "rejected"                  # 退回


class CrewReport(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "crew_reports"

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=True
    )
    crew_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("crews.id"), index=True)
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("milestones.id", ondelete="SET NULL"), nullable=True
    )
    photos: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)  # R2 URL / 暫存
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Line 原始 message id(R2 上線前用來事後抓圖)
    line_message_ids: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    gps_lat: Mapped[float | None] = mapped_column(Numeric(10, 6), nullable=True)
    gps_lng: Mapped[float | None] = mapped_column(Numeric(10, 6), nullable=True)
    gps_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    status: Mapped[CrewReportStatus] = mapped_column(
        Enum(CrewReportStatus, name="crew_report_status"),
        default=CrewReportStatus.pending_review,
        server_default=CrewReportStatus.pending_review.value,
    )
    mark_completed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    reviewed_by_staff_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("staff_members.id"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
