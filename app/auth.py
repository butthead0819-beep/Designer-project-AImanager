"""Supabase Auth — 驗證前端帶來的 JWT。

未設定 SUPABASE_JWT_SECRET 時放行(demo 不被卡),設定後 ops API 一律需有效 token。
"""
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

_bearer = HTTPBearer(auto_error=False)


async def require_user(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict | None:
    secret = settings.supabase_jwt_secret
    if not secret:
        return None  # 未設定 → demo 放行
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登入")
    try:
        payload = jwt.decode(
            cred.credentials, secret, algorithms=["HS256"], audience="authenticated"
        )
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登入憑證無效或過期")
    return payload
