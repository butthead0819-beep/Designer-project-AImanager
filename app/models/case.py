"""作品集案例（Case）— 三格對比展示（規格書 2.1）。"""
from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models._mixins import Timestamps, UUIDPrimaryKey


class Case(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "cases"

    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 三格：平面施工圖 → 渲染圖 → 完工照（同視角）
    panel_1_floor_plan: Mapped[str | None] = mapped_column(String(500), nullable=True)
    panel_2_render: Mapped[str | None] = mapped_column(String(500), nullable=True)
    panel_3_photo: Mapped[str | None] = mapped_column(String(500), nullable=True)
    render_angle_metadata: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 驗收清單進度
    checklist_total: Mapped[int] = mapped_column(Integer, default=0)
    checklist_done: Mapped[int] = mapped_column(Integer, default=0)
    # 「同視角驗證」badge；published 控制是否在前台首頁顯示
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    published: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
