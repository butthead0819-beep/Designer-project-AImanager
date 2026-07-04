"""案場（Project）、里程碑（Milestone）、工班指派（CrewAssignment）。"""
import enum
import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class ProjectStatus(str, enum.Enum):
    planning = "planning"
    active = "active"
    completed = "completed"
    warranty = "warranty"


class Project(UUIDPrimaryKey, Timestamps, Base):
    """模組 A — 案場管理。"""

    __tablename__ = "projects"

    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    area_sqm: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    budget_total: Mapped[float | None] = mapped_column(Numeric(12, 2), nullable=True)
    budget_committed: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # 業主追蹤頁 token（公開唯讀授權）
    line_track_token: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), default=uuid.uuid4, unique=True, index=True
    )
    status: Mapped[ProjectStatus] = mapped_column(
        Enum(ProjectStatus, name="project_status"), default=ProjectStatus.planning
    )
    owner_binding_code: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)

    client = relationship("Client", back_populates="projects")
    milestones: Mapped[list["Milestone"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Milestone.sort_order"
    )
    crew_assignments: Mapped[list["CrewAssignment"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


# 模組 B 預設施工階段（建立案場時可一鍵帶入）
DEFAULT_MILESTONES = [
    "設計定案 + 合約簽署",
    "拆除工程",
    "水電配管",
    "泥作 / 砌磚",
    "木作 / 天花板",
    "油漆 / 磁磚",
    "系統傢具安裝",
    "燈具 / 衛浴設備",
    "驗收 + 交屋",
]


class Milestone(UUIDPrimaryKey, Timestamps, Base):
    """模組 B — 里程碑追蹤。"""

    __tablename__ = "milestones"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(default=0)
    planned_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    photos: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)  # R2 URLs
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project = relationship("Project", back_populates="milestones")


class CrewAssignment(UUIDPrimaryKey, Timestamps, Base):
    """模組 D — 工班指派（crews 表於 Phase 3 補上，此處先存基本指派）。"""

    __tablename__ = "crew_assignments"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("milestones.id", ondelete="SET NULL"), nullable=True
    )
    # 連到 Crew 身分(綁 Line 後用此查派工);保留 crew_name 顯示用、向後相容
    crew_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("crews.id", ondelete="SET NULL"), index=True, nullable=True
    )
    crew_name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)  # 水電/木作/泥作…
    date_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    date_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    # 自助開案精靈：統包確認撞期後仍送出時記錄
    conflict_overridden: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    # 統包關心：工班進度
    status: Mapped[str] = mapped_column(
        String(20), default="scheduled", server_default="scheduled"
    )  # scheduled/in_progress/done
    actual_days: Mapped[int | None] = mapped_column(nullable=True)  # 實際施工天數(回報)
    remaining_days: Mapped[int | None] = mapped_column(nullable=True)  # 工班自估剩餘天數(回報)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    project = relationship("Project", back_populates="crew_assignments")
