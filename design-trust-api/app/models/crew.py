"""工班身分（Crew）— 綁定 Line userId,用於派工查詢與現場回報。"""
import enum

from sqlalchemy import Boolean, Enum, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class BindingStatus(str, enum.Enum):
    unbound = "unbound"    # 尚未產生綁定碼
    pending = "pending"    # 已產生綁定碼,等工班輸入
    active = "active"      # 已綁定 Line


class Crew(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "crews"

    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)  # 主要工種
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    line_user_id: Mapped[str | None] = mapped_column(
        String(80), unique=True, index=True, nullable=True
    )
    binding_code: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)
    binding_status: Mapped[BindingStatus] = mapped_column(
        Enum(BindingStatus, name="crew_binding_status"),
        default=BindingStatus.unbound,
        server_default=BindingStatus.unbound.value,
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
