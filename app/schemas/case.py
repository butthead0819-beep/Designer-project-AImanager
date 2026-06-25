"""Case schemas。前台 /api/cases 用 `case_id` 對應前端 Case 型別。"""
import uuid

from pydantic import BaseModel, ConfigDict, Field


class CaseBase(BaseModel):
    title: str
    description: str | None = None
    panel_1_floor_plan: str | None = None
    panel_2_render: str | None = None
    panel_3_photo: str | None = None
    render_angle_metadata: str | None = None
    checklist_total: int = 0
    checklist_done: int = 0
    verified: bool = False
    published: bool = True
    sort_order: int = 0


class CaseCreate(CaseBase):
    pass


class CaseUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    panel_1_floor_plan: str | None = None
    panel_2_render: str | None = None
    panel_3_photo: str | None = None
    render_angle_metadata: str | None = None
    checklist_total: int | None = None
    checklist_done: int | None = None
    verified: bool | None = None
    published: bool | None = None
    sort_order: int | None = None


class CaseOut(CaseBase):
    model_config = ConfigDict(from_attributes=True)

    # 前端用 case_id，對應 ORM 的 id
    case_id: uuid.UUID = Field(validation_alias="id")
