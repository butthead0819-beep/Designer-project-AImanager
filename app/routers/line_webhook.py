"""Line webhook 接收骨架 — POST /webhook/line。

簽章驗證 + 事件分派。實際的意圖解析與回覆在 services/line_handler.py。
Phase 2 才會接上真正的 Line push；此處先把事件導到 handler 並記錄。
"""
import base64
import hashlib
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.services import line_handler

router = APIRouter(prefix="/webhook", tags=["line"])


def _verify_signature(body: bytes, signature: str | None) -> bool:
    if not settings.line_channel_secret:
        # 開發階段未設定 secret 時放行，方便本地測試
        return True
    if not signature:
        return False
    mac = hmac.new(settings.line_channel_secret.encode(), body, hashlib.sha256).digest()
    expected = base64.b64encode(mac).decode()
    return hmac.compare_digest(expected, signature)


@router.post("/line", status_code=status.HTTP_200_OK)
async def line_webhook(
    request: Request,
    x_line_signature: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    body = await request.body()
    if not _verify_signature(body, x_line_signature):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid signature")

    payload = await request.json()
    replies: list[dict] = []
    for event in payload.get("events", []):
        if event.get("type") != "message" or event.get("message", {}).get("type") != "text":
            continue
        line_user_id = event.get("source", {}).get("userId")
        text = event["message"]["text"]
        reply_text = await line_handler.handle_line_message(line_user_id, text, db)
        # Phase 2：改用 reply_token 呼叫 Line reply API。此處先回傳供測試。
        replies.append({"reply_token": event.get("replyToken"), "text": reply_text})

    return {"ok": True, "replies": replies}
