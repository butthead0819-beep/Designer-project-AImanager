"""Unit tests for the owner-message sanitization layer.

comms_dispatch.dispatch is tested end-to-end with both line_push.push_messages
and llm_client.sanitize_for_owner monkeypatched — no real network calls.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""

import pytest

from app.services import line_push, llm_client
from app.services.comms_dispatch import DispatchStatus, dispatch
from app.services.comms_policy import MessageType, Role


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_recorder(monkeypatch):
    """Patch line_push.push_messages and return a list that collects calls."""
    calls = []

    async def _recorder(to, messages):
        calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    return calls


def _patch_sanitize(monkeypatch, fake):
    """Replace llm_client.sanitize_for_owner with *fake* (an async callable)."""
    monkeypatch.setattr(llm_client, "sanitize_for_owner", fake)


# ---------------------------------------------------------------------------
# (a) client-bound text is replaced by the sanitized text before send
# ---------------------------------------------------------------------------

async def test_client_text_is_sanitized(monkeypatch):
    calls = _make_recorder(monkeypatch)

    async def _fake_sanitize(text, message_type=""):
        return "SANITIZED"

    _patch_sanitize(monkeypatch, _fake_sanitize)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    payload = [{"type": "text", "text": "original message"}]
    res = await dispatch(
        Role.designer, Role.client, MessageType.designer_answer, payload, to="U_OWNER"
    )

    assert res.status == DispatchStatus.sent
    assert len(calls) == 1
    sent = calls[0]["messages"]
    assert sent[0]["text"] == "SANITIZED"
    assert "original message" not in sent[0]["text"]


# ---------------------------------------------------------------------------
# (b) one failure then success → sanitized text is sent
# ---------------------------------------------------------------------------

async def test_retry_once_on_failure_then_success(monkeypatch):
    calls = _make_recorder(monkeypatch)
    attempt = {"n": 0}

    async def _flaky(text, message_type=""):
        attempt["n"] += 1
        if attempt["n"] == 1:
            raise RuntimeError("transient error")
        return "RETRY_OK"

    _patch_sanitize(monkeypatch, _flaky)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    payload = [{"type": "text", "text": "hello"}]
    res = await dispatch(
        Role.designer, Role.client, MessageType.designer_answer, payload, to="U1"
    )

    assert res.status == DispatchStatus.sent
    assert calls[0]["messages"][0]["text"] == "RETRY_OK"
    assert attempt["n"] == 2


# ---------------------------------------------------------------------------
# (c) two failures → safe generic fallback sent; raw text NOT present
# ---------------------------------------------------------------------------

async def test_double_failure_sends_safe_fallback(monkeypatch):
    calls = _make_recorder(monkeypatch)

    async def _always_fail(text, message_type=""):
        raise RuntimeError("always fails")

    _patch_sanitize(monkeypatch, _always_fail)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    raw = "message RAWSECRET123 confidential"
    payload = [{"type": "text", "text": raw}]
    res = await dispatch(
        Role.system, Role.client, MessageType.milestone_notice, payload, to="U1"
    )

    assert res.status == DispatchStatus.sent
    sent_text = calls[0]["messages"][0]["text"]
    assert "RAWSECRET123" not in sent_text
    assert raw not in sent_text
    # Fallback must be non-empty
    assert len(sent_text) > 0


# ---------------------------------------------------------------------------
# (d) crew/contractor recipient is NOT sanitized
# ---------------------------------------------------------------------------

async def test_non_client_recipient_not_sanitized(monkeypatch):
    calls = _make_recorder(monkeypatch)

    async def _should_not_be_called(text, message_type=""):
        pytest.fail("sanitize_for_owner must not be called for non-client recipients")

    _patch_sanitize(monkeypatch, _should_not_be_called)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    raw = "raw progress report"
    payload = [{"type": "text", "text": raw}]
    res = await dispatch(
        Role.crew, Role.contractor, MessageType.progress_report, payload, to="U_CONTRACTOR"
    )

    assert res.status == DispatchStatus.sent
    assert calls[0]["messages"][0]["text"] == raw


# ---------------------------------------------------------------------------
# (e) sanitize_owner_messages=False → client text sent raw, sanitizer never called
# ---------------------------------------------------------------------------

async def test_flag_off_sends_raw_to_client(monkeypatch):
    calls = _make_recorder(monkeypatch)

    async def _should_not_be_called(text, message_type=""):
        pytest.fail("sanitize_for_owner must not be called when flag is off")

    _patch_sanitize(monkeypatch, _should_not_be_called)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    raw = "raw client text"
    payload = [{"type": "text", "text": raw}]
    res = await dispatch(
        Role.designer, Role.client, MessageType.designer_answer, payload, to="U_OWNER"
    )

    assert res.status == DispatchStatus.sent
    assert calls[0]["messages"][0]["text"] == raw


# ---------------------------------------------------------------------------
# (f) image payload to client passes through unchanged; sanitizer not called
# ---------------------------------------------------------------------------

async def test_image_payload_passthrough(monkeypatch):
    calls = _make_recorder(monkeypatch)

    async def _should_not_be_called(text, message_type=""):
        pytest.fail("sanitize_for_owner must not be called for non-text messages")

    _patch_sanitize(monkeypatch, _should_not_be_called)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    image_msg = {"type": "image", "originalContentUrl": "https://example.com/img.jpg",
                 "previewImageUrl": "https://example.com/img.jpg"}
    payload = [image_msg]
    res = await dispatch(
        Role.designer, Role.client, MessageType.designer_answer, payload, to="U_OWNER"
    )

    assert res.status == DispatchStatus.sent
    assert calls[0]["messages"] == [image_msg]


# ---------------------------------------------------------------------------
# (g) no-op when gemini_api_key is empty
# ---------------------------------------------------------------------------

async def test_sanitize_for_owner_noop_when_no_key(monkeypatch):
    monkeypatch.setattr("app.services.llm_client.settings.gemini_api_key", "")
    result = await llm_client.sanitize_for_owner("original text", "designer_answer")
    assert result == "original text"
