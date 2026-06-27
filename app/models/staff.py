"""內部團隊（StaffMember）— 統包/設計師,驗證工班回報的把關者。"""
import enum

from sqlalchemy import Boolean, Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class StaffRole(str, enum.Enum):
    designer = "designer"      # 設計師
    contractor = "contractor"  # 統包
    # 兩者同權,皆可驗證工班回報


class StaffMember(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "staff_members"

    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[StaffRole] = mapped_column(Enum(StaffRole, name="staff_role"))
    line_user_id: Mapped[str | None] = mapped_column(
        String(80), unique=True, index=True, nullable=True
    )
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)  # 之後接 Supabase
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
