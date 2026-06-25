"""業主（Client）model，含 Line 綁定。"""
from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.models.project import Project


class Client(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "clients"

    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # Line 綁定：webhook 以 line_user_id 反查 client
    line_user_id: Mapped[str | None] = mapped_column(String(80), unique=True, index=True, nullable=True)

    projects: Mapped[list["Project"]] = relationship(back_populates="client")
