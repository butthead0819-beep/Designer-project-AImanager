"""自助開案精靈後端服務層。

提供三個核心操作：
  issue_setup_token   — 統包簽發短效連結（DB 限流、重簽作廢舊未用）
  validate_token      — 驗證權杖有效性（不消耗）
  consume_token       — 條件更新標記 used_at（冪等 submit 守衛）
"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.setup_token import SetupToken
from app.models.staff import StaffMember

_HOURLY_LIMIT = 5
_TOKEN_TTL_HOURS = 24


class RateLimitError(Exception):
    """每小時簽發次數已達上限。"""


async def issue_setup_token(db: AsyncSession, staff: StaffMember, prefill: dict | None = None) -> SetupToken:
    """Sign a fresh opaque setup token for *staff*.

    Rate-limits to 5 issuances per staff per hour (DB COUNT, not in-memory).
    Voids existing unused tokens for the same staff before creating a new one.
    Raises RateLimitError when the hourly cap is reached.

    *prefill* (optional): 創辦人建草稿時攜帶的表單初值(dict),統包開頁即見已填、檢視微調即送出。
    """
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(hours=1)

    count_result = await db.execute(
        select(func.count()).select_from(SetupToken).where(
            SetupToken.staff_id == staff.id,
            SetupToken.created_at > window_start,
        )
    )
    issued_count = count_result.scalar_one()
    if issued_count >= _HOURLY_LIMIT:
        raise RateLimitError(f"每小時最多簽發 {_HOURLY_LIMIT} 次，請稍後再試。")

    # void the staff's existing unused tokens
    await db.execute(
        update(SetupToken)
        .where(
            SetupToken.staff_id == staff.id,
            SetupToken.used_at.is_(None),
            SetupToken.voided_at.is_(None),
        )
        .values(voided_at=now)
    )

    token_str = secrets.token_urlsafe(32)
    token = SetupToken(
        token=token_str,
        staff_id=staff.id,
        expires_at=now + timedelta(hours=_TOKEN_TTL_HOURS),
        prefill=prefill,
    )
    db.add(token)
    await db.commit()
    await db.refresh(token)
    return token


async def validate_token(db: AsyncSession, token_str: str) -> SetupToken | None:
    """Return the SetupToken if it exists, is not expired, not used, and not voided."""
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(SetupToken).where(
            SetupToken.token == token_str,
            SetupToken.expires_at > now,
            SetupToken.used_at.is_(None),
            SetupToken.voided_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def validate_token_allow_used(db: AsyncSession, token_str: str) -> SetupToken | None:
    """Like validate_token but PERMITS an already-used token (still blocks expired/voided).

    Submit-only. A network-timeout retry re-sends the same (now-used) token;
    consume_token's conditional UPDATE then returns 'not claimed' and the submit
    handler replays the existing project instead of 401-ing the contractor into
    re-opening a duplicate case. Non-submit endpoints keep the strict validate_token.
    """
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(SetupToken).where(
            SetupToken.token == token_str,
            SetupToken.expires_at > now,
            SetupToken.voided_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def consume_token(db: AsyncSession, token: SetupToken) -> bool:
    """Mark the token as used via a conditional UPDATE (idempotent).

    Returns True if this call claimed the token (rowcount == 1).
    Returns False if another call already claimed it (rowcount == 0).
    """
    now = datetime.now(timezone.utc)
    result = await db.execute(
        update(SetupToken)
        .where(SetupToken.id == token.id, SetupToken.used_at.is_(None))
        .values(used_at=now)
    )
    return result.rowcount == 1
