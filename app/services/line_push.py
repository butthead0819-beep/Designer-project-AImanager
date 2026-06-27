"""Line Push / Reply 封裝(主動推播 + 回覆),供工班通報與驗證流程使用。"""
import logging

import httpx

from app.config import settings

logger = logging.getLogger("line_push")
PUSH_URL = "https://api.line.me/v2/bot/message/push"
REPLY_URL = "https://api.line.me/v2/bot/message/reply"


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.line_channel_access_token}"}


async def push_messages(to: str | None, messages: list[dict]) -> None:
    """主動推播一串 Line 訊息給某個 userId。"""
    if not settings.line_channel_access_token or not to:
        logger.info("[PUSH skipped] to=%s messages=%s", to, messages)
        return
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(PUSH_URL, headers=_headers(), json={"to": to, "messages": messages})
        if resp.status_code != 200:
            logger.warning("Line push failed: %s %s", resp.status_code, resp.text)


async def reply_messages(reply_token: str | None, messages: list[dict]) -> None:
    """用 reply_token 回覆一串 Line 訊息。"""
    if not settings.line_channel_access_token or not reply_token:
        logger.info("[REPLY skipped] messages=%s", messages)
        return
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            REPLY_URL, headers=_headers(), json={"replyToken": reply_token, "messages": messages}
        )
        if resp.status_code != 200:
            logger.warning("Line reply failed: %s %s", resp.status_code, resp.text)


async def push_text(to: str | None, text: str) -> None:
    await push_messages(to, [{"type": "text", "text": text}])


def text_msg(text: str) -> dict:
    return {"type": "text", "text": text}
