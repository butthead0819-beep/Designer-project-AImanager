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


async def sanitize_owner_payload(
    payload: list[dict],
    message_type: "MessageType | str" = "",
    *,
    fallback_to_original: bool = False,
) -> list[dict]:
    """Sanitize each TEXT message in a Line payload into company voice.

    Honors settings.sanitize_owner_messages (off → return payload unchanged).
    Retries llm_client.sanitize_for_owner once on failure; on repeated failure
    returns the original text when fallback_to_original is True, or a safe
    generic notice when False. Non-text messages pass through unchanged.
    """
    if not settings.sanitize_owner_messages:
        return payload
    mt_str = message_type.value if isinstance(message_type, MessageType) else str(message_type)
    result: list[dict] = []
    for msg in payload:
        if msg.get("type") == "text":
            text = msg["text"]
            try:
                new_text = await llm_client.sanitize_for_owner(text, mt_str)
            except Exception:
                try:
                    new_text = await llm_client.sanitize_for_owner(text, mt_str)
                except Exception:
                    new_text = text if fallback_to_original else _safe_fallback(message_type)
            result.append({**msg, "text": new_text})
        else:
            result.append(msg)
    return result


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

    if Role(recipient) == Role.client:
        payload = await sanitize_owner_payload(payload, message_type)

    await line_push.push_messages(to, payload)
    return DispatchResult(DispatchStatus.sent)
