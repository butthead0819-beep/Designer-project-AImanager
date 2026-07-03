"""Repository helpers for pending conversational state (PendingComm table).

排隊制:同一 (line_user_id, kind) 可累積多筆,先進先出(created_at)。
bot 一次只「開」隊首那題;打字回覆永遠對應隊首,答完由呼叫端送出下一題。
"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pending_comms import PendingComm


async def set_pending(db: AsyncSession, line_user_id: str, kind: str, ref_id: str) -> None:
    """Enqueue: 加入隊尾。同 (user, kind, ref_id) 已在隊中則不動(保留原順位),then commit."""
    exists = (
        await db.execute(
            select(PendingComm.id).where(
                PendingComm.line_user_id == line_user_id,
                PendingComm.kind == kind,
                PendingComm.ref_id == ref_id,
            ).limit(1)
        )
    ).scalar_one_or_none()
    if exists is not None:
        return
    db.add(PendingComm(line_user_id=line_user_id, kind=kind, ref_id=ref_id))
    await db.commit()


def _queue_query(line_user_id: str, kind: str):
    return (
        select(PendingComm)
        .where(PendingComm.line_user_id == line_user_id, PendingComm.kind == kind)
        .order_by(PendingComm.created_at.asc())
    )


async def pop_pending(db: AsyncSession, line_user_id: str, kind: str) -> str | None:
    """Dequeue 隊首: return oldest ref_id and delete that row, or None if empty."""
    row = (await db.execute(_queue_query(line_user_id, kind))).scalars().first()
    if row is None:
        return None
    ref_id = row.ref_id
    await db.delete(row)
    await db.commit()
    return ref_id


async def pop_pending_ref(db: AsyncSession, line_user_id: str, kind: str, ref_id: str) -> bool:
    """移除隊中特定一筆(不限隊首),回傳是否有移除。用於改由他人接手/後台已處理的情況。"""
    row = (
        await db.execute(
            select(PendingComm).where(
                PendingComm.line_user_id == line_user_id,
                PendingComm.kind == kind,
                PendingComm.ref_id == ref_id,
            )
        )
    ).scalars().first()
    if row is None:
        return False
    await db.delete(row)
    await db.commit()
    return True


async def peek_pending(db: AsyncSession, line_user_id: str, kind: str) -> str | None:
    """Return 隊首 ref_id WITHOUT deleting, or None if empty."""
    row = (await db.execute(_queue_query(line_user_id, kind))).scalars().first()
    return row.ref_id if row else None


async def count_pending(db: AsyncSession, line_user_id: str, kind: str) -> int:
    """隊列長度。"""
    return (
        await db.execute(
            select(func.count()).select_from(PendingComm).where(
                PendingComm.line_user_id == line_user_id,
                PendingComm.kind == kind,
            )
        )
    ).scalar_one()


async def newest_pending_kind(db: AsyncSession, line_user_id: str, kinds: list[str]) -> str | None:
    """在指定 kinds 中,回傳該使用者『最新建立』的 pending kind(依 created_at),或 None。

    用來消歧同一人同時持有多種 pending(如統包既有 staff_reject 又被轉來 designer_answer):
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
