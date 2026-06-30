"""Central communications dispatcher — the single transport chokepoint.

Consults comms_policy for every outbound message and either calls line_push
(allowed) or short-circuits with blocked. Status in {sent, blocked};
only blocked never touches line_push.
"""

import enum
from dataclasses import dataclass

from app.services import line_push
from app.services.comms_policy import MessageType, Role, policy_decision


class DispatchStatus(str, enum.Enum):
    sent = "sent"
    blocked = "blocked"


@dataclass(frozen=True)
class DispatchResult:
    status: DispatchStatus
    detail: str | None = None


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

    await line_push.push_messages(to, payload)
    return DispatchResult(DispatchStatus.sent)
