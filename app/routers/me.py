"""目前登入者資訊 — GET /api/me（前端用來做角色感知 UI）。"""
from fastapi import APIRouter, Depends

from app.auth import current_staff, require_user
from app.config import settings
from app.models.staff import StaffMember

router = APIRouter(prefix="/api/me", tags=["me"])


@router.get("")
async def get_me(
    user: dict | None = Depends(require_user),
    staff: StaffMember | None = Depends(current_staff),
) -> dict:
    demo = not settings.supabase_url
    return {
        "demo": demo,
        "email": (user or {}).get("email"),
        "is_staff": staff is not None,
        "staff_id": str(staff.id) if staff else None,
        "name": staff.name if staff else None,
        # demo 模式無角色限制 → 視為全權(contractor)；登記者用其實際角色
        "role": staff.role.value if staff else ("contractor" if demo else None),
    }
