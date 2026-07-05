"""待推播訊息暫存:對話中繼狀態的 DB 持久層。

排隊制:同一 (line_user_id, kind) 可累積多筆(FIFO,依 created_at),故無唯一鍵;
同 (user, kind, ref_id) 的去重由 repository 層處理。
"""
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class PendingComm(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "pending_comms"

    line_user_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    ref_id: Mapped[str] = mapped_column(String(64))
