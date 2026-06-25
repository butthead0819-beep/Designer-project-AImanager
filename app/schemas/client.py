"""Client schemas。"""
import uuid

from pydantic import BaseModel, ConfigDict


class ClientCreate(BaseModel):
    name: str
    phone: str | None = None
    email: str | None = None
    line_user_id: str | None = None


class ClientOut(ClientCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
