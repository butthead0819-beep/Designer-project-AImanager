"""Fragment buffer: accumulate split messages per sender, then process combined text.

Inbound text messages are buffered in the DB (message_fragments table) when the sender
has a pending conversational state (crew_etc / owner_question / designer_answer /
staff_reject).  After a configurable silence window with no newer fragment, the combined
text is routed through the same handler logic a single message would hit and the result
is pushed to the sender via push_messages.

owner_unbind is explicitly NOT buffered (確定解除 keeps working immediately).
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.message_fragment import MessageFragment
from app.repositories.pending_comms import peek_pending

logger = logging.getLogger("fragment_buffer")

# Pending comm kinds that trigger buffering (order matters: first match wins)
_BUFFERABLE_KINDS = ("crew_etc", "owner_question", "designer_answer", "staff_reject")

# Keep strong references to background tasks to prevent GC
_background_tasks: set[asyncio.Task] = set()


async def is_bufferable(db: AsyncSession, line_user_id: str) -> str | None:
    """Return the first bufferable pending-comm kind for this sender, or None.

    owner_unbind is intentionally absent from the list — 確定解除 must never be delayed.
    """
    for kind in _BUFFERABLE_KINDS:
        ref = await peek_pending(db, line_user_id, kind)
        if ref is not None:
            return kind
    return None


async def append(
    db: AsyncSession, line_user_id: str, kind: str, text: str, reply_token: str | None = None
) -> None:
    """Upsert the buffer row for this sender, appending the new fragment.

    Keeps the LATEST fragment's reply token so the flush can answer with a free
    reply first and only fall back to a quota-counted push if that fails.
    """
    row = (
        await db.execute(
            select(MessageFragment).where(MessageFragment.line_user_id == line_user_id)
        )
    ).scalars().first()
    if row is None:
        db.add(MessageFragment(
            line_user_id=line_user_id, kind=kind, fragments=text, reply_token=reply_token
        ))
    else:
        row.fragments = row.fragments + "、" + text
        row.kind = kind  # Update in case pending kind changed
        if reply_token:
            row.reply_token = reply_token  # latest fragment's token wins
    await db.commit()


def schedule(line_user_id: str) -> None:
    """Fire-and-forget asyncio task that flushes after the silence window."""
    task = asyncio.create_task(_process_if_quiet(line_user_id))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def _process_if_quiet(line_user_id: str) -> None:
    try:
        # Capture updated_at before sleeping so we can detect newer fragments
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(MessageFragment).where(MessageFragment.line_user_id == line_user_id)
                )
            ).scalars().first()
            if row is None:
                return
            captured = row.updated_at

        await asyncio.sleep(settings.fragment_merge_seconds)

        # Reload and check freshness
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(MessageFragment).where(MessageFragment.line_user_id == line_user_id)
                )
            ).scalars().first()
            if row is None:
                return  # Already flushed by another path

            row_time = row.updated_at
            cap_time = captured
            # Normalize to UTC for comparison
            if row_time.tzinfo is None:
                row_time = row_time.replace(tzinfo=timezone.utc)
            if cap_time.tzinfo is None:
                cap_time = cap_time.replace(tzinfo=timezone.utc)

            if row_time > cap_time:
                return  # Newer fragment arrived; its task will flush

        await flush_buffer(line_user_id)
    except Exception:
        logger.exception("_process_if_quiet failed for %s", line_user_id)


async def flush_buffer(line_user_id: str) -> None:
    """Pop the buffer row and route the combined text to the appropriate handler.

    Opens its own DB session (the original request session is long closed by push time).
    Pushes the result to the sender via push_messages.
    """
    try:
        # Pop the buffer row
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(MessageFragment).where(MessageFragment.line_user_id == line_user_id)
                )
            ).scalars().first()
            if row is None:
                return
            combined = row.fragments
            reply_token = row.reply_token
            await db.delete(row)
            await db.commit()

        if not combined:
            return

        # Resolve actor and dispatch combined text
        async with AsyncSessionLocal() as db:
            from app.services.identity import resolve_actor
            kind, actor = await resolve_actor(db, line_user_id)

            # Lazy import to avoid circular import (line_webhook imports fragment_buffer)
            from app.routers.line_webhook import _sanitize_reply, route_text
            messages = await route_text(db, kind, actor, line_user_id, combined, _flush_mode=True)
            if messages:
                messages = await _sanitize_reply(kind, messages)

        if messages:
            from app.services import line_push
            # Reply-first: the last fragment's reply token is free; push counts
            # against the monthly quota, so it is only the fallback.
            delivered = await line_push.reply_messages(reply_token, messages)
            if not delivered:
                await line_push.push_messages(line_user_id, messages)
    except Exception:
        logger.exception("flush_buffer failed for %s", line_user_id)


async def flush_stale(db: AsyncSession, line_user_id: str) -> None:
    """Flush a stale buffer row (older than the silence window) for this sender.

    Called at the start of route_text so that buffers that survived a restart are
    drained on the sender's next incoming message.
    """
    try:
        row = (
            await db.execute(
                select(MessageFragment).where(MessageFragment.line_user_id == line_user_id)
            )
        ).scalars().first()
        if row is None:
            return

        row_time = row.updated_at
        if row_time.tzinfo is None:
            row_time = row_time.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        threshold = timedelta(seconds=settings.fragment_merge_seconds)

        if (now - row_time) >= threshold:
            await flush_buffer(line_user_id)
    except Exception:
        logger.exception("flush_stale failed for %s", line_user_id)
