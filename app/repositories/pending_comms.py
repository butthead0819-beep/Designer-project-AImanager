"""Repository helpers for pending conversational state (PendingComm table)."""
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pending_comms import PendingComm


async def set_pending(db: AsyncSession, line_user_id: str, kind: str, ref_id: str) -> None:
    """Upsert: replace any existing (line_user_id, kind) row, then commit."""
    await db.execute(
        delete(PendingComm).where(
            PendingComm.line_user_id == line_user_id,
            PendingComm.kind == kind,
        )
    )
    db.add(PendingComm(line_user_id=line_user_id, kind=kind, ref_id=ref_id))
    await db.commit()


async def pop_pending(db: AsyncSession, line_user_id: str, kind: str) -> str | None:
    """Return ref_id and delete the row in one committed operation, or None if absent."""
    row = (
        await db.execute(
            select(PendingComm).where(
                PendingComm.line_user_id == line_user_id,
                PendingComm.kind == kind,
            )
        )
    ).scalars().first()
    if row is None:
        return None
    ref_id = row.ref_id
    await db.delete(row)
    await db.commit()
    return ref_id


async def peek_pending(db: AsyncSession, line_user_id: str, kind: str) -> str | None:
    """Return ref_id WITHOUT deleting, or None if absent."""
    row = (
        await db.execute(
            select(PendingComm).where(
                PendingComm.line_user_id == line_user_id,
                PendingComm.kind == kind,
            )
        )
    ).scalars().first()
    return row.ref_id if row else None
