"""Central communications dispatcher — the single transport chokepoint.

Consults comms_policy for every outbound message and either calls line_push
(allowed) or short-circuits with blocked. Status in {sent, blocked};
only blocked never touches line_push.
"""

import enum
from dataclasses import dataclass

from app.config import settings
from app.services import line_push, llm_client
from app.services.comms_policy import MessageType, Role, policy_decision


class DispatchStatus(str, enum.Enum):
    sent = "sent"
    blocked = "blocked"


@dataclass(frozen=True)
class DispatchResult:
    status: DispatchStatus
    detail: str | None = None


_SAFE_FALLBACKS: dict[str, str] = {
    "designer_answer":     "請業主稍候，我們正在為您確認設計細節，稍後回覆。",
    "milestone_notice":    "您的案場有進度更新，我們稍後為您說明。",
    "change_order_notice": "有一項變更需與您確認，我們稍後與您聯繫。",
}
_SAFE_FALLBACK_DEFAULT = "我們有訊息要通知您，稍後為您說明。"


def _safe_fallback(message_type: "MessageType | str") -> str:
    key = message_type.value if isinstance(message_type, MessageType) else str(message_type)
    return _SAFE_FALLBACKS.get(key, _SAFE_FALLBACK_DEFAULT)


async def _sanitize_text(text: str, message_type: "MessageType | str") -> str:
    """Sanitize a single text string with retry-once; returns safe generic fallback on failure."""
    mt_str = message_type.value if isinstance(message_type, MessageType) else str(message_type)
    try:
        return await llm_client.sanitize_for_owner(text, mt_str)
    except Exception:
        try:
            return await llm_client.sanitize_for_owner(text, mt_str)
        except Exception:
            return _safe_fallback(message_type)


async def dispatch(
    sender: "Role | str",
    recipient: "Role | str",
    message_type: "MessageType | str",
    payload: list[dict],
    *,
    to: str | None = None,
) -> DispatchResult:
    """Route an outbound message through policy then transport.

    Returns DispatchResult with status in {sent, blocked}.
    blocked never touches line_push.
    """
    decision = policy_decision(sender, recipient, message_type)

    if not decision.allowed:
        return DispatchResult(DispatchStatus.blocked)

    if settings.sanitize_owner_messages and Role(recipient) == Role.client:
        sanitized: list[dict] = []
        for msg in payload:
            if msg.get("type") == "text":
                new_text = await _sanitize_text(msg["text"], message_type)
                sanitized.append({**msg, "text": new_text})
            else:
                sanitized.append(msg)
        payload = sanitized

    await line_push.push_messages(to, payload)
    return DispatchResult(DispatchStatus.sent)
