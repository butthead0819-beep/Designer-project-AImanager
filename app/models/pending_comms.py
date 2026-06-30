"""待推播訊息暫存:對話中繼狀態的 DB 持久層。"""
from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class PendingComm(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "pending_comms"
    __table_args__ = (UniqueConstraint("line_user_id", "kind", name="uq_pending_comms_user_kind"),)

    line_user_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    ref_id: Mapped[str] = mapped_column(String(64))
