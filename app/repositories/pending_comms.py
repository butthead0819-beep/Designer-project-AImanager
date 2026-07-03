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


async def newest_pending_kind(db: AsyncSession, line_user_id: str, kinds: list[str]) -> str | None:
    """在指定 kinds 中,回傳該使用者『最新建立』的 pending kind(依 created_at),或 None。

    用來消歧同一人同時持有多個 pending(如統包既有 staff_reject 又被轉來 designer_answer):
    以最近一次進入的對話狀態為準,避免固定分支順序把後到的回覆吃錯。
    """
    if not kinds:
        return None
    row = (
        await db.execute(
            select(PendingComm)
            .where(
                PendingComm.line_user_id == line_user_id,
                PendingComm.kind.in_(kinds),
            )
            .order_by(PendingComm.created_at.desc())
        )
    ).scalars().first()
    return row.kind if row else None
