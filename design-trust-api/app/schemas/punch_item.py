"""缺失 / 驗收清單 schemas。"""
import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict

from app.models.punch_item import PunchSeverity, PunchStatus


class PunchItemCreate(BaseModel):
    title: str
    description: str | None = None
    location: str | None = None
    category: str | None = None
    severity: PunchSeverity = PunchSeverity.medium
    milestone_id: uuid.UUID | None = None
    crew_id: uuid.UUID | None = None
    due_date: date | None = None
    photos: list[str] = []


class PunchItemUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    location: str | None = None
    category: str | None = None
    severity: PunchSeverity | None = None
    status: PunchStatus | None = None
    milestone_id: uuid.UUID | None = None
    crew_id: uuid.UUID | None = None
    due_date: date | None = None
    photos: list[str] | None = None
    fix_photos: list[str] | None = None


class PunchItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID | None
    crew_id: uuid.UUID | None
    title: str
    description: str | None
    location: str | None
    category: str | None
    severity: PunchSeverity
    status: PunchStatus
    photos: list[str]
    fix_photos: list[str]
    due_date: date | None
    fixed_at: datetime | None
    verified_at: datetime | None
    created_at: datetime
