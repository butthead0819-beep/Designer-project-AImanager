"""設計問題 / RFI — 統包與設計師之間的設計疑義往來。"""
import enum
import uuid

from sqlalchemy import ARRAY, Enum, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class DesignIssueStatus(str, enum.Enum):
    open = "open"          # 待設計師回覆
    answered = "answered"  # 已回覆
    closed = "closed"      # 結案


class DesignIssue(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "design_issues"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)  # 統包提出的疑義
    raised_by: Mapped[str | None] = mapped_column(String(80), nullable=True)  # 統包/工班/業主
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)  # 水電/泥作/木作…
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)  # 設計師回覆
    photos: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, server_default="{}")  # 業主提問附圖
    status: Mapped[DesignIssueStatus] = mapped_column(
        Enum(DesignIssueStatus, name="design_issue_status"), default=DesignIssueStatus.open
    )
