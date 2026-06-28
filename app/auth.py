"""Supabase Auth — 驗證前端帶來的 access token。

用 Supabase REST(GET /auth/v1/user)驗證 token,不需 JWT secret,
也不在意新版(asymmetric)或舊版(HS256)簽章方式。
未設定 supabase_url 時放行(demo 不被卡),設定後 ops API 一律需有效 token。
"""
import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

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
