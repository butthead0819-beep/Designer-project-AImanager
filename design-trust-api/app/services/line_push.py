"""Line messaging 封裝 — 兩條獨立通道:

Channel 1 — Dispatcher-private PUSH (主動推播):
  push_messages(to, messages) / push_text(to, text)
  主動推播至某 userId。此通道為 comms_dispatch.dispatch() 的私有通道,
  僅 app/services/comms_dispatch.py 可呼叫(policy-gated,role/system 訊息)。
  任何其他呼叫端若需推播,應透過 dispatch() — 嚴禁繞過。

Channel 2 — Webhook REPLY (同步回覆):
  reply_messages(reply_token, messages)
  透過 LINE replyToken 同步回覆觸發本次 webhook 的發話者。
  此通道限 app/routers/line_webhook.py 與 app/services/fragment_buffer.py(碎訊合併的
  延後回覆,使用最後一則入站訊息的 reply token;失敗才 fallback 到 push)直接呼叫。

Out of scope — Payload builders (非發送):
  text_msg(text) / image_msg(url) 回傳 dict,不發送任何訊息,
  可在任何地方呼叫。
"""
import logging

import httpx

from app.config import settings

logger = logging.getLogger("line_push")
PUSH_URL = "https://api.line.me/v2/bot/message/push"
REPLY_URL = "https://api.line.me/v2/bot/message/reply"
CONTENT_URL = "https://api-data.line.me/v2/bot/message/{message_id}/content"


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.line_channel_access_token}"}


async def fetch_message_content(message_id: str) -> tuple[bytes, str] | None:
    """抓取使用者傳來的圖片/檔案原始內容。回傳 (bytes, content_type)。

    Line 訊息內容有時效(數分鐘),故工班一傳照片就要立刻抓下來上 R2。
    未設 token / 抓取失敗時回 None,呼叫端應退回佔位圖。
    """
    if not settings.line_channel_access_token or not message_id:
        return None
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(CONTENT_URL.format(message_id=message_id), headers=_headers())
        if resp.status_code != 200:
            logger.warning("Line content fetch failed: %s %s", resp.status_code, resp.text[:200])
            return None
        return resp.content, resp.headers.get("content-type", "image/jpeg")
    except httpx.HTTPError:
        logger.exception("Line content fetch error")
        return None


async def push_messages(to: str | None, messages: list[dict]) -> None:
    """主動推播一串 Line 訊息給某個 userId。"""
    if not settings.line_channel_access_token or not to:
        logger.info("[PUSH skipped] to=%s messages=%s", to, messages)
        return
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(PUSH_URL, headers=_headers(), json={"to": to, "messages": messages})
        if resp.status_code != 200:
            logger.warning("Line push failed: %s %s", resp.status_code, resp.text)


async def reply_messages(reply_token: str | None, messages: list[dict]) -> bool:
    """用 reply_token 回覆一串 Line 訊息。回傳是否視為已送達。

    回傳 False(token 缺失/過期/已用/HTTP 錯誤)時,呼叫端可 fallback 到 push。
    dev 未設 channel token 時視為已處理(True),避免觸發無意義的 push fallback。
    """
    if not reply_token:
        return False
    if not settings.line_channel_access_token:
        logger.info("[REPLY skipped] messages=%s", messages)
        return True
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                REPLY_URL, headers=_headers(), json={"replyToken": reply_token, "messages": messages}
            )
        if resp.status_code != 200:
            logger.warning("Line reply failed: %s %s", resp.status_code, resp.text)
            return False
        return True
    except httpx.HTTPError:
        logger.exception("Line reply error")
        return False


async def push_text(to: str | None, text: str) -> None:
    await push_messages(to, [{"type": "text", "text": text}])


def text_msg(text: str) -> dict:
    return {"type": "text", "text": text}


def image_msg(url: str) -> dict:
    # Line 要求 https；R2 公開網址即 https
    return {"type": "image", "originalContentUrl": url, "previewImageUrl": url}
