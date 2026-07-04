"""創辦人後台：為某統包建立『預填草稿』的開案連結。

流程(設計文件 T9 / A1)：創辦人拿到統包口頭給的案件資料 → 在後台填草稿 → 產生一條
預填權杖連結 → 傳給統包 → 統包手機開啟即見已填欄位，檢視微調即送出＝他自己開的案。

本 router 掛在 _auth（require_user）之下，只有登入的後台使用者能簽發。
權杖本身沿用 setup_wizard.issue_setup_token（同限流/作廢/TTL），額外攜帶 prefill。
"""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import resolve_web_base_url
from app.database import get_db
from app.models.staff import StaffMember, StaffRole
from app.services import setup_wizard

router = APIRouter(prefix="/api", tags=["setup-links"])


class PrefillTrade(BaseModel):
    crew_id: uuid.UUID | None = None
    crew_name: str = ""
    category: str | None = None
    date_start: str | None = None  # ISO date str; wizard hydrates directly into <input type=date>
    date_end: str | None = None


class SetupLinkRequest(BaseModel):
    contractor_staff_id: uuid.UUID
    project_name: str = ""
    address: str | None = None
    owner_name: str = ""
    trades: list[PrefillTrade] = []


@router.post("/setup-links")
async def create_setup_link(
    body: SetupLinkRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """簽發預填開案連結。回 { url, token, expires_at }。"""
    staff = await db.get(StaffMember, body.contractor_staff_id)
    if staff is None or staff.role != StaffRole.contractor:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="請指定一位統包。")

    prefill = {
        "project_name": body.project_name,
        "address": body.address,
        "owner_name": body.owner_name,
        "trades": [t.model_dump(mode="json") for t in body.trades],
    }
    try:
        token = await setup_wizard.issue_setup_token(db, staff, prefill=prefill)
    except setup_wizard.RateLimitError as e:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e))

    base = resolve_web_base_url()  # fail-fast if unset — never emits a localhost link
    return {
        "url": f"{base}/setup/{token.token}",
        "token": token.token,
        "expires_at": token.expires_at.isoformat(),
    }
