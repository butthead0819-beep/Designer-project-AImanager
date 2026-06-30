"""Unit tests for comms_dispatch.dispatch().

line_push.push_messages is monkeypatched so no real network call is made.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""

import pytest

from app.services import line_push
from app.services.comms_dispatch import DispatchStatus, dispatch
from app.services.comms_policy import MessageType, Role


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _make_recorder(monkeypatch):
    """Return calls_list and patch line_push.push_messages."""
    calls = []

    async def _recorder(to, messages):
        calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    return calls


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

async def test_allowed_message_sends(monkeypatch):
    calls = _make_recorder(monkeypatch)
    payload = [{"type": "text", "text": "hi"}]

    res = await dispatch(
        Role.crew, Role.contractor, MessageType.progress_report, payload, to="U1"
    )

    assert res.status == DispatchStatus.sent
    assert len(calls) == 1
    assert calls[0]["to"] == "U1"
    assert calls[0]["messages"] == payload


async def test_blocked_message_does_not_send(monkeypatch):
    calls = _make_recorder(monkeypatch)

    res = await dispatch(
        Role.crew, Role.client, MessageType.progress_report,
        [{"type": "text", "text": "hi"}], to="U1"
    )

    assert res.status == DispatchStatus.blocked
    assert len(calls) == 0


async def test_system_to_client_milestone_notice_sends(monkeypatch):
    """system->client milestone_notice is now plain-allowed and reaches line_push."""
    calls = _make_recorder(monkeypatch)

    res = await dispatch(
        Role.system, Role.client, MessageType.milestone_notice,
        [{"type": "text", "text": "milestone hit"}], to="U1"
    )

    assert res.status == DispatchStatus.sent
    assert len(calls) == 1
    assert calls[0]["to"] == "U1"
