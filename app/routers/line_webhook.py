"""Line webhook 接收骨架 — POST /webhook/line。

簽章驗證 + 事件分派。實際的意圖解析與回覆在 services/line_handler.py。
Phase 2 才會接上真正的 Line push；此處先把事件導到 handler 並記錄。
"""
import base64
import hashlib
import hmac
import logging

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.services import line_handler

logger = logging.getLogger("line_webhook")
router = APIRouter(prefix="/webhook", tags=["line"])


async def _reply_to_line(reply_token: str | None, text: str) -> None:
    """用 reply_token 透過 Line Reply API 回覆業主。"""
    if not settings.line_channel_access_token or not reply_token:
        return
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            "https://api.line.me/v2/bot/message/reply",
            headers={"Authorization": f"Bearer {settings.line_channel_access_token}"},
            json={"replyToken": reply_token, "messages": [{"type": "text", "text": text}]},
        )
        if resp.status_code != 200:
            logger.warning("Line reply failed: %s %s", resp.status_code, resp.text)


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
    for event in payload.get("events", []):
        if event.get("type") != "message" or event.get("message", {}).get("type") != "text":
            continue
        line_user_id = event.get("source", {}).get("userId")
        text = event["message"]["text"]
        logger.info("[LINE] from userId=%s text=%r", line_user_id, text)
        try:
            reply_text = await line_handler.handle_line_message(line_user_id, text, db)
        except Exception:
            # LLM 暫時忙線（如 Gemini 503）或其他錯誤時，給業主友善回覆而非靜默
            logger.exception("handle_line_message failed")
            reply_text = "不好意思，系統忙線中，請稍後再傳一次 🙏"
        await _reply_to_line(event.get("replyToken"), reply_text)

    return {"ok": True}
