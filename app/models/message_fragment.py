"""Fragment buffer for multi-message inputs (one live buffer row per sender)."""
from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class MessageFragment(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "message_fragments"
    __table_args__ = (UniqueConstraint("line_user_id", name="uq_message_fragments_user"),)

    line_user_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    fragments: Mapped[str] = mapped_column(Text, default="")
    # 最後一則碎訊的 reply token:flush 時優先用 reply(免費),失敗才 push(計額度)
    reply_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
