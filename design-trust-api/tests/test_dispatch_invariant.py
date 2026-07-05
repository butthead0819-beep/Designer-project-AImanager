"""Architecture-invariant test: enforce the two-channel rule for line_push.

Channel 1 (dispatcher-private PUSH): push_messages / push_text
  — call sites must exist ONLY in app/services/comms_dispatch.py and app/services/line_push.py

Channel 2 (webhook REPLY): reply_messages
  — call sites must exist ONLY in line_webhook, fragment_buffer (deferred reply) and line_push

text_msg / image_msg are pure dict builders and are explicitly out of scope.
"""

import pathlib
import re

APP_DIR = pathlib.Path(__file__).resolve().parent.parent / "app"

PUSH_PATTERN = re.compile(r"\bpush_messages\s*\(|\bpush_text\s*\(")
REPLY_PATTERN = re.compile(r"\breply_messages\s*\(")

PUSH_ALLOWLIST = {
    "app/services/comms_dispatch.py",
    "app/services/line_push.py",
    # fragment_buffer delivers delayed push replies (reply tokens are single-use; can't use reply_messages)
    "app/services/fragment_buffer.py",
}
REPLY_ALLOWLIST = {
    "app/routers/line_webhook.py",
    "app/services/fragment_buffer.py",  # deferred webhook reply: flush answers with the inbound reply token
    "app/services/line_push.py",
}

repo_root = pathlib.Path(__file__).resolve().parent.parent


def _repo_relative(path: pathlib.Path) -> str:
    return path.relative_to(repo_root).as_posix()


def test_push_channel_callers_only_in_dispatcher():
    """push_messages/push_text must not be called outside comms_dispatch or line_push."""
    violations = []
    for py_file in APP_DIR.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        if PUSH_PATTERN.search(text):
            rel = _repo_relative(py_file)
            if rel not in PUSH_ALLOWLIST:
                violations.append(rel)
    assert not violations, (
        "push_messages/push_text called outside the sanctioned dispatcher channel — "
        f"offending files: {violations}"
    )


def test_reply_channel_callers_only_in_webhook():
    """reply_messages must not be called outside line_webhook or line_push."""
    violations = []
    for py_file in APP_DIR.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        if REPLY_PATTERN.search(text):
            rel = _repo_relative(py_file)
            if rel not in REPLY_ALLOWLIST:
                violations.append(rel)
    assert not violations, (
        "reply_messages called outside the sanctioned webhook reply channel — "
        f"offending files: {violations}"
    )
