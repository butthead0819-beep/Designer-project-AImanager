"""Supabase Auth — 驗證前端帶來的 access token。

用 Supabase REST(GET /auth/v1/user)驗證 token,不需 JWT secret,
也不在意新版(asymmetric)或舊版(HS256)簽章方式。
未設定 supabase_url 時放行(demo 不被卡),設定後 ops API 一律需有效 token。
"""
import logging

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.staff import StaffMember, StaffRole

logger = logging.getLogger("auth")
_bearer = HTTPBearer(auto_error=False)


async def require_user(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict | None:
    if not settings.supabase_url:
        return None  # 未設定 → demo 放行
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登入")
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(
                f"{settings.supabase_url}/auth/v1/user",
                headers={
                    "Authorization": f"Bearer {cred.credentials}",
                    "apikey": settings.supabase_anon_key,
                },
            )
    except httpx.HTTPError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "驗證服務暫時無法連線")
    if resp.status_code != 200:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登入憑證無效或過期")
    return resp.json()


async def current_staff(
    user: dict | None = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> StaffMember | None:
    """把登入者(Supabase email)對應到 StaffMember，取得角色。

    demo(未設 supabase)或 email 未登記為 staff 時回 None；呼叫端自行決定是否放行。
    """
    if not user:
        return None
    email = (user.get("email") or "").strip().lower()
    if not email:
        return None
    row = await db.execute(
        select(StaffMember).where(StaffMember.email.ilike(email), StaffMember.active.is_(True))
    )
    return row.scalar_one_or_none()


def require_role(*roles: StaffRole):
    """角色閘門 factory。財務等敏感 router 用 require_role(StaffRole.contractor)。

    相容性策略:demo / 未對應帳號預設放行(回溯相容)。
    設定 RBAC_ENFORCE=true 後，staff 未對應帳號也回 403（完整鎖權模式）。
    有對應 staff 但角色不符，兩種模式都回 403。
    """

    async def _guard(staff: StaffMember | None = Depends(current_staff)) -> StaffMember | None:
        if staff is None:
            if settings.rbac_enforce:
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN,
                    "此帳號尚未對應到 staff，RBAC 已啟用",
                )
            return None  # demo / 未登記 → 放行（回溯相容）
        if staff.role not in roles:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"此功能僅限 {'/'.join(r.value for r in roles)}，您的角色為 {staff.role.value}",
            )
        return staff

    return _guard
