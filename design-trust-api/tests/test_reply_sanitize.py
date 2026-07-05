"""Unit tests for reply-path sanitization.

Tests _sanitize_reply (webhook seam) and sanitize_owner_payload (shared helper)
with llm_client.sanitize_for_owner monkeypatched — no real network calls.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""

import pytest

from app.services import llm_client
from app.routers.line_webhook import _sanitize_reply
from app.services.comms_dispatch import _SAFE_FALLBACK_DEFAULT


def _patch_sanitize(monkeypatch, fake):
    monkeypatch.setattr(llm_client, "sanitize_for_owner", fake)


# ---------------------------------------------------------------------------
# (a) client reply text is sanitized
# ---------------------------------------------------------------------------

async def test_client_reply_text_is_sanitized(monkeypatch):
    async def _fake(text, message_type=""):
        return "SANITIZED"

    _patch_sanitize(monkeypatch, _fake)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    result = await _sanitize_reply("client", [{"type": "text", "text": "original"}])

    assert result[0]["text"] == "SANITIZED"


# ---------------------------------------------------------------------------
# (b) crew/staff replies are NOT sanitized; sanitizer is never called
# ---------------------------------------------------------------------------

async def test_crew_reply_not_sanitized(monkeypatch):
    async def _should_not_be_called(text, message_type=""):
        pytest.fail("sanitize_for_owner must not be called for crew replies")

    _patch_sanitize(monkeypatch, _should_not_be_called)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    msg = {"type": "text", "text": "crew message"}
    result = await _sanitize_reply("crew", [msg])

    assert result == [msg]


async def test_staff_reply_not_sanitized(monkeypatch):
    async def _should_not_be_called(text, message_type=""):
        pytest.fail("sanitize_for_owner must not be called for staff replies")

    _patch_sanitize(monkeypatch, _should_not_be_called)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    msg = {"type": "text", "text": "staff message"}
    result = await _sanitize_reply("staff", [msg])

    assert result == [msg]


# ---------------------------------------------------------------------------
# (c) sanitize_owner_messages=False → client reply is returned raw; sanitizer not called
# ---------------------------------------------------------------------------

async def test_flag_off_leaves_client_reply_raw(monkeypatch):
    async def _should_not_be_called(text, message_type=""):
        pytest.fail("sanitize_for_owner must not be called when flag is off")

    _patch_sanitize(monkeypatch, _should_not_be_called)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    raw = "raw reply text"
    result = await _sanitize_reply("client", [{"type": "text", "text": raw}])

    assert result[0]["text"] == raw


# ---------------------------------------------------------------------------
# (d) on repeated sanitize failure, reply falls back to ORIGINAL text (not generic notice)
# ---------------------------------------------------------------------------

async def test_sanitize_failure_falls_back_to_original(monkeypatch):
    async def _always_fail(text, message_type=""):
        raise RuntimeError("sanitize error")

    _patch_sanitize(monkeypatch, _always_fail)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    original = "please confirm the tile selection"
    result = await _sanitize_reply("client", [{"type": "text", "text": original}])

    assert result[0]["text"] == original
    assert result[0]["text"] != _SAFE_FALLBACK_DEFAULT


# ---------------------------------------------------------------------------
# (e) non-text (image) messages pass through unchanged; sanitizer not called
# ---------------------------------------------------------------------------

async def test_non_text_passthrough(monkeypatch):
    async def _should_not_be_called(text, message_type=""):
        pytest.fail("sanitize_for_owner must not be called for non-text messages")

    _patch_sanitize(monkeypatch, _should_not_be_called)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", True)

    image_msg = {
        "type": "image",
        "originalContentUrl": "https://example.com/img.jpg",
        "previewImageUrl": "https://example.com/img.jpg",
    }
    result = await _sanitize_reply("client", [image_msg])

    assert result == [image_msg]
