"""Pure, declarative communication policy layer for Design Trust.

Defines which role-to-role message flows are allowed and which require
contractor review before release.  No I/O, no DB, no network — pure dict
lookup.  Step 3 wires this into the comms dispatcher.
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
    requires_review: bool


_DENY = PolicyDecision(allowed=False, requires_review=False)

# Declarative policy matrix.  Combinations absent from this table are
# default-deny (including all crew->client flows, which is the guardrail).
_POLICY: dict[tuple[Role, Role, MessageType], PolicyDecision] = {
    # crew -> contractor: progress report for contractor verification
    (Role.crew, Role.contractor, MessageType.progress_report): PolicyDecision(allowed=True, requires_review=False),

    # contractor -> crew: dispatch / reject / punch
    (Role.contractor, Role.crew, MessageType.dispatch_order): PolicyDecision(allowed=True, requires_review=False),
    (Role.contractor, Role.crew, MessageType.reject_notice):   PolicyDecision(allowed=True, requires_review=False),
    (Role.contractor, Role.crew, MessageType.punch_notice):    PolicyDecision(allowed=True, requires_review=False),

    # owner <-> designer Q&A
    (Role.client, Role.designer, MessageType.owner_question):  PolicyDecision(allowed=True, requires_review=False),
    (Role.designer, Role.client, MessageType.designer_answer): PolicyDecision(allowed=True, requires_review=False),

    # system -> staff reminders / conflict notices
    (Role.system, Role.contractor, MessageType.reminder):         PolicyDecision(allowed=True, requires_review=False),
    (Role.system, Role.designer,   MessageType.reminder):         PolicyDecision(allowed=True, requires_review=False),
    (Role.system, Role.crew,       MessageType.reminder):         PolicyDecision(allowed=True, requires_review=False),
    (Role.system, Role.contractor, MessageType.schedule_conflict): PolicyDecision(allowed=True, requires_review=False),
    (Role.system, Role.designer,   MessageType.schedule_conflict): PolicyDecision(allowed=True, requires_review=False),

    # system -> client: crew-report downstream effects; contractor must approve before release
    (Role.system, Role.client, MessageType.milestone_notice):     PolicyDecision(allowed=True, requires_review=True),
    (Role.system, Role.client, MessageType.change_order_notice):  PolicyDecision(allowed=True, requires_review=True),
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
