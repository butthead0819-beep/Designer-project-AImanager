"""Pure, declarative communication policy layer for Design Trust.

Defines which role-to-role message flows are allowed and which are blocked.
No I/O, no DB, no network — pure dict lookup.
"""

import enum
from dataclasses import dataclass


class MessageType(str, enum.Enum):
    progress_report = "progress_report"
    dispatch_order = "dispatch_order"
    reject_notice = "reject_notice"
    punch_notice = "punch_notice"
    owner_question = "owner_question"
    designer_answer = "designer_answer"
    milestone_notice = "milestone_notice"
    change_order_notice = "change_order_notice"
    reminder = "reminder"
    schedule_conflict = "schedule_conflict"


class Role(str, enum.Enum):
    crew = "crew"
    contractor = "contractor"
    designer = "designer"
    client = "client"   # 業主/owner — mirrors identity's 'client' kind
    system = "system"


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool


_DENY = PolicyDecision(allowed=False)

# Declarative policy matrix.  Combinations absent from this table are
# default-deny (including all crew->client flows, which is the guardrail).
_POLICY: dict[tuple[Role, Role, MessageType], PolicyDecision] = {
    # crew -> contractor: progress report for contractor verification
    (Role.crew, Role.contractor, MessageType.progress_report): PolicyDecision(allowed=True),

    # contractor -> crew: dispatch / reject / punch
    (Role.contractor, Role.crew, MessageType.dispatch_order): PolicyDecision(allowed=True),
    (Role.contractor, Role.crew, MessageType.reject_notice):   PolicyDecision(allowed=True),
    (Role.contractor, Role.crew, MessageType.punch_notice):    PolicyDecision(allowed=True),

    # owner <-> designer Q&A
    (Role.client, Role.designer, MessageType.owner_question):  PolicyDecision(allowed=True),
    (Role.designer, Role.client, MessageType.designer_answer): PolicyDecision(allowed=True),

    # 業主提問轉統包:設計師按「轉統包」轉工程類問題;無設計師時業主提問直接落統包。
    # 這是唯一的內部轉遞路徑(承載業主原生問題),非內部群聊,故開放。
    (Role.designer, Role.contractor, MessageType.owner_question): PolicyDecision(allowed=True),
    (Role.client, Role.contractor, MessageType.owner_question):   PolicyDecision(allowed=True),
    # 轉來的問題由統包回覆業主
    (Role.contractor, Role.client, MessageType.designer_answer):  PolicyDecision(allowed=True),

    # system -> staff reminders / conflict notices
    (Role.system, Role.contractor, MessageType.reminder):         PolicyDecision(allowed=True),
    (Role.system, Role.designer,   MessageType.reminder):         PolicyDecision(allowed=True),
    (Role.system, Role.crew,       MessageType.reminder):         PolicyDecision(allowed=True),
    (Role.system, Role.contractor, MessageType.schedule_conflict): PolicyDecision(allowed=True),
    (Role.system, Role.designer,   MessageType.schedule_conflict): PolicyDecision(allowed=True),

    # system -> crew: punch-item assignment notice
    (Role.system, Role.crew, MessageType.punch_notice):           PolicyDecision(allowed=True),

    # system -> client: crew-report downstream notifications (allowed — sends directly)
    (Role.system, Role.client, MessageType.milestone_notice):     PolicyDecision(allowed=True),
    (Role.system, Role.client, MessageType.change_order_notice):  PolicyDecision(allowed=True),
}


def policy_decision(
    sender: "Role | str",
    recipient: "Role | str",
    message_type: "MessageType | str",
) -> PolicyDecision:
    """Return the PolicyDecision for the given sender/recipient/message_type.

    Accepts either Role/MessageType enum members or their string values.
    Returns default-deny for any unknown or unregistered combination.
    """
    try:
        s = Role(sender)
        r = Role(recipient)
        m = MessageType(message_type)
    except ValueError:
        return _DENY

    return _POLICY.get((s, r, m), _DENY)
