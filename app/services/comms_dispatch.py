"""Central communications dispatcher — the single transport chokepoint (Step 2).

Consults comms_policy for every outbound message and either calls line_push
(allowed, no review) or short-circuits with blocked/queued.  No caller is
migrated in this step; Step 3 wires existing handlers through here.
"""

import enum
from dataclasses import dataclass

from app.services import line_push
from app.services.comms_policy import MessageType, Role, policy_decision


class DispatchStatus(str, enum.Enum):
    sent = "sent"
    blocked = "blocked"
    queued = "queued"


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

    Returns DispatchResult with status in {sent, blocked, queued}.
    blocked and queued paths never touch line_push.
    """
    decision = policy_decision(sender, recipient, message_type)

    if not decision.allowed:
        return DispatchResult(DispatchStatus.blocked)

    if decision.requires_review:
        return DispatchResult(DispatchStatus.queued)

    await line_push.push_messages(to, payload)
    return DispatchResult(DispatchStatus.sent)
