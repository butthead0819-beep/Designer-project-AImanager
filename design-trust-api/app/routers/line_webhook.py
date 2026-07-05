"""Line webhook — POST /webhook/line。

簽章驗證 → 依來人角色(工班/內部/業主/未綁)分流:
  - 業主文字  → line_handler(既有 Q&A,Gemini)
  - 工班文字  → 查派工 / 說明
  - 工班圖片  → 建待驗證回報 + 推播統包/設計師
  - 內部文字  → 退回原因 / 新增工班 / 說明
  - postback  → 工班選案場 / 內部驗證(通過/退回)
  - 未綁定    → 綁定碼流程
工班分支永不接觸業主(資訊緩衝層)。
"""
import base64
import hashlib
import hmac
import logging
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings, resolve_web_base_url
from app.database import get_db
from app.models.staff import StaffRole
from app.repositories.pending_comms import newest_pending_kind
from app.services import comms_dispatch, crew_handler, fragment_buffer, identity, line_handler, line_push, onboarding, owner_binding, owner_qa, setup_wizard, verify_handler
from app.services.line_push import text_msg
from app.services.setup_wizard import RateLimitError

logger = logging.getLogger("line_webhook")
router = APIRouter(prefix="/webhook", tags=["line"])


async def _sanitize_reply(kind: str, messages: list[dict]) -> list[dict]:
    if kind == "client":
        return await comms_dispatch.sanitize_owner_payload(messages, fallback_to_original=True)
    return messages


def _verify_signature(body: bytes, signature: str | None) -> bool:
    if not settings.line_channel_secret:
        return True  # 開發未設 secret 時放行
    if not signature:
        return False
    mac = hmac.new(settings.line_channel_secret.encode(), body, hashlib.sha256).digest()
    expected = base64.b64encode(mac).decode()
    return hmac.compare_digest(expected, signature)


async def route_text(db: AsyncSession, kind: str, actor, line_user_id: str, text: str, _flush_mode: bool = False, reply_token: str | None = None) -> list[dict]:
    """Dispatch an inbound text message to the appropriate handler.

    When _flush_mode is True (called from fragment_buffer.flush_buffer), buffering
    logic is skipped so the combined text is processed directly without re-buffering.
    """
    if not _flush_mode:
        await fragment_buffer.flush_stale(db, line_user_id)
        kind_pending = await fragment_buffer.is_bufferable(db, line_user_id)
        if kind_pending:
            await fragment_buffer.append(db, line_user_id, kind_pending, text, reply_token=reply_token)
            fragment_buffer.schedule(line_user_id)
            return []

    if kind == "client":
        lifecycle = await owner_binding.handle_owner_text(db, actor, line_user_id, text)
        if lifecycle is not None:
            return lifecycle
        qa = await owner_qa.handle_owner_text(db, line_user_id, text)
        if qa is not None:
            return qa
        reply = await line_handler.handle_line_message(line_user_id, text, db)
        return [text_msg(reply)]
    if kind == "crew":
        return await crew_handler.handle_crew_text(db, actor, text)
    if kind == "staff":
        # 同一人可能同時持有 staff_reject(剛按退回)與 designer_answer(被轉來的業主提問);
        # 以最新進入的對話狀態決定先消費哪個,避免固定順序把後到的回覆吃錯(B2)。
        newest = await newest_pending_kind(db, line_user_id, ["staff_reject", "designer_answer"])
        if newest == "designer_answer":
            answer = await owner_qa.handle_designer_answer(db, line_user_id, text)
            if answer is not None:
                return answer
            reason = await verify_handler.handle_staff_reject_reason(db, actor, text)
            if reason is not None:
                return reason
        else:
            reason = await verify_handler.handle_staff_reject_reason(db, actor, text)
            if reason is not None:
                return reason
            answer = await owner_qa.handle_designer_answer(db, line_user_id, text)
            if answer is not None:
                return answer
        if text.strip() == "開案":
            if actor.role != StaffRole.contractor:
                return [text_msg("開案精靈由統包操作，設計師無需使用此功能。")]
            try:
                token = await setup_wizard.issue_setup_token(db, actor)
            except RateLimitError as e:
                return [text_msg(str(e))]
            try:
                base = resolve_web_base_url()
            except RuntimeError:
                return [text_msg("系統尚未就緒：網址設定缺失，請聯繫管理員後再試。")]
            wizard_url = f"{base}/setup/{token.token}"
            return [text_msg(f"請點以下連結開啟自助開案精靈（24 小時內有效）：\n{wizard_url}")]
        if text.strip().startswith("新增工班"):
            return await crew_handler.staff_create_crew(db, text)
        return [text_msg(onboarding.STAFF_GUIDE)]
    # unknown → 綁定碼
    return await crew_handler.try_bind(db, line_user_id, text)


async def _route_message(db, kind, actor, event) -> list[dict]:
    msg = event.get("message", {})
    mtype = msg.get("type")
    line_user_id = event.get("source", {}).get("userId")

    if mtype == "image":
        if kind == "crew":
            return await crew_handler.handle_crew_image(db, actor, msg.get("id"), "")
        if kind == "client":
            return await owner_qa.handle_owner_image(db, actor, msg.get("id"), line_user_id)
        return [text_msg("收到照片了。如需提問請傳照片後接著用文字描述問題。")]

    if mtype != "text":
        return []  # 其他訊息型別(貼圖/位置…)Phase A 先略
    text = msg.get("text", "")

    return await route_text(db, kind, actor, line_user_id, text, reply_token=event.get("replyToken"))


async def _route_postback(db, kind, actor, event) -> list[dict]:
    data = parse_qs(event.get("postback", {}).get("data", ""))
    action = (data.get("action") or [""])[0]
    report_id = (data.get("report") or [""])[0]

    if action == "pick_project":
        if kind != "crew":
            return []
        project_id = (data.get("project") or [""])[0]
        return await crew_handler.handle_pick_project(db, actor, report_id, project_id)

    if action in ("approve", "approve_complete", "reject"):
        if kind != "staff":
            return [text_msg("只有統包/設計師可以驗證。")]
        return await verify_handler.handle_verify_postback(db, actor, action, report_id)

    if action == "fwd_contractor":
        if kind != "staff":
            return []
        issue_id = (data.get("issue") or [""])[0]
        return await owner_qa.forward_to_contractor(db, actor, issue_id)

    return []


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
        etype = event.get("type")
        if etype not in ("message", "postback"):
            continue
        line_user_id = event.get("source", {}).get("userId")
        kind, actor = await identity.resolve_actor(db, line_user_id)
        logger.info("[LINE] %s from kind=%s userId=%s", etype, kind, line_user_id)
        try:
            if etype == "message":
                messages = await _route_message(db, kind, actor, event)
            else:
                messages = await _route_postback(db, kind, actor, event)
        except Exception:
            logger.exception("webhook handler failed")
            messages = [text_msg("不好意思,系統忙線中,請稍後再試 🙏")]
        if messages:
            messages = await _sanitize_reply(kind, messages)
            await line_push.reply_messages(event.get("replyToken"), messages)

    return {"ok": True}
