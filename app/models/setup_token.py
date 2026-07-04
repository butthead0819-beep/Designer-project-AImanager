"""自助開案精靈權杖（SetupToken）— 統包簽發的短效連結憑證。"""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class SetupToken(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "setup_tokens"

    # 不透明隨機碼（URL-safe base64），URL 攜帶，唯一索引加速查驗
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    staff_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("staff_members.id", ondelete="CASCADE"), index=True, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 冪等 submit 回放：成功建案後記錄對應的 project_id，重送時直接回傳已建案資料
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    # 創辦人建草稿發預填連結時，攜帶的表單初值（案名/地址/業主/工種排期）；統包開頁即見已填。
    prefill: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
