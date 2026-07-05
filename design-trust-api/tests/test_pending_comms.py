"""Tests for pending_comms persistence and the crew->client guardrail.

DB-backed tests use AsyncSessionLocal directly (requires Postgres running).
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""

import pytest

from app.database import AsyncSessionLocal, engine
from app.repositories.pending_comms import pop_pending, set_pending
from app.services import line_push
from app.services.comms_dispatch import DispatchStatus, dispatch
from app.services.comms_policy import MessageType, Role

_TEST_USER = "U_test_pending_restart"
_TEST_KIND = "staff_reject"
_TEST_REF = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        await pop_pending(db, _TEST_USER, _TEST_KIND)


async def test_pending_comms_restart_survival():
    """State committed in session A must be readable in a completely fresh session B."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db_a:
            await set_pending(db_a, _TEST_USER, _TEST_KIND, _TEST_REF)
        # db_a is closed; data is in DB only

        async with AsyncSessionLocal() as db_b:
            result = await pop_pending(db_b, _TEST_USER, _TEST_KIND)
        assert result == _TEST_REF

        # second pop must return None (row was deleted)
        async with AsyncSessionLocal() as db_c:
            result2 = await pop_pending(db_c, _TEST_USER, _TEST_KIND)
        assert result2 is None
    finally:
        await _cleanup()



async def test_crew_to_client_guardrail_via_dispatch(monkeypatch):
    """crew->client must be blocked by dispatch and must never call line_push.push_messages."""
    calls = []

    async def _recorder(to, messages):
        calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)

    result = await dispatch(
        Role.crew, Role.client, MessageType.progress_report,
        [{"type": "text", "text": "sneaky owner msg"}], to="U_owner",
    )

    assert result.status == DispatchStatus.blocked
    assert calls == []
