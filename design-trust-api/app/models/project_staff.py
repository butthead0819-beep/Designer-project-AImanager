"""人員↔案場歸屬（ProjectStaff）— 誰是這個案子的設計師/統包。"""
import uuid

from sqlalchemy import Enum, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey
from app.models.staff import StaffRole


class ProjectStaff(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "project_staff"
    __table_args__ = (UniqueConstraint("project_id", "staff_id", "role", name="uq_project_staff"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    staff_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("staff_members.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[StaffRole] = mapped_column(Enum(StaffRole, name="staff_role", create_type=False))
