"""Project / Milestone / CrewAssignment 的 Pydantic v2 schemas。"""
import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict

from app.models.project import ProjectStatus


class ProjectBase(BaseModel):
    name: str
    address: str | None = None
    area_sqm: float | None = None
    budget_total: float | None = None
    start_date: date | None = None
    expected_end: date | None = None


class ProjectCreate(ProjectBase):
    client_id: uuid.UUID
    seed_default_milestones: bool = True  # 是否帶入預設 9 階段


class ProjectUpdate(BaseModel):
    name: str | None = None
    address: str | None = None
    area_sqm: float | None = None
    budget_total: float | None = None
    budget_committed: float | None = None
    start_date: date | None = None
    expected_end: date | None = None
    actual_end: date | None = None
    status: ProjectStatus | None = None


class ProjectOut(ProjectBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    client_id: uuid.UUID
    budget_committed: float
    actual_end: date | None
    line_track_token: uuid.UUID
    status: ProjectStatus
    created_at: datetime


class MilestoneBase(BaseModel):
    name: str
    sort_order: int = 0
    planned_date: date | None = None
    notes: str | None = None


class MilestoneCreate(MilestoneBase):
    pass


class MilestoneUpdate(BaseModel):
    name: str | None = None
    sort_order: int | None = None
    planned_date: date | None = None
    actual_date: date | None = None
    photos: list[str] | None = None
    notes: str | None = None


class MilestoneOut(MilestoneBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    actual_date: date | None
    photos: list[str]
    notified_at: datetime | None
