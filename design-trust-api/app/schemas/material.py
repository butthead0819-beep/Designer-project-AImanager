"""Material schemas。"""
import uuid

from pydantic import BaseModel, ConfigDict


class MaterialBase(BaseModel):
    category: str
    brand: str | None = None
    model: str | None = None
    color_code: str | None = None
    supplier: str | None = None
    unit_price: float | None = None
    qty: float | None = None
    photo_url: str | None = None
    milestone_id: uuid.UUID | None = None


class MaterialCreate(MaterialBase):
    pass


class MaterialOut(MaterialBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
