"""自助開案精靈 — 四個 /setup/* endpoints。

身分驗證：
  GET /setup/{token}       → 權杖在 URL（僅此 endpoint；wizard 用此換 header token）
  POST /setup/*            → X-Setup-Token 請求 header（不放 URL）

所有 POST 端點不推播業主；所有錯誤都有明確回應，不靜默失敗。
"""
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.client import Client
from app.models.crew import Crew
from app.models.project import (
    CrewAssignment,
    DEFAULT_MILESTONES,
    Milestone,
    Project,
    ProjectStatus,
)
from app.models.project_staff import ProjectStaff
from app.models.setup_token import SetupToken
from app.models.staff import StaffRole
from app.services import owner_binding
from app.services.crew_handler import create_crew_with_code
from app.services.setup_wizard import consume_token, validate_token, validate_token_allow_used

router = APIRouter(prefix="/setup", tags=["setup-wizard"])

_INVALID_TOKEN_MSG = "連結已失效，請回 Line 輸入「開案」重新取得。"


# ──────────────────────────────────────────────────────────────
# Shared header-token dependency (POST endpoints)
# ──────────────────────────────────────────────────────────────

async def _get_token(
    x_setup_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> SetupToken:
    if not x_setup_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=_INVALID_TOKEN_MSG)
    token = await validate_token(db, x_setup_token)
    if token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=_INVALID_TOKEN_MSG)
    return token


async def _get_token_for_submit(
    x_setup_token: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> SetupToken:
    """Submit permits an already-used token so a timeout-retry replays the existing
    project (see validate_token_allow_used). Still blocks missing/expired/voided."""
    if not x_setup_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=_INVALID_TOKEN_MSG)
    token = await validate_token_allow_used(db, x_setup_token)
    if token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=_INVALID_TOKEN_MSG)
    return token


# ──────────────────────────────────────────────────────────────
# Pydantic schemas
# ──────────────────────────────────────────────────────────────

class TradeWindow(BaseModel):
    crew_id: uuid.UUID | None = None
    crew_name: str
    category: str | None = None
    date_start: date | None = None
    date_end: date | None = None
    conflict_overridden: bool = False


class ConflictCheckRequest(BaseModel):
    trades: list[TradeWindow]


class CreateCrewRequest(BaseModel):
    name: str
    category: str | None = None


class SubmitRequest(BaseModel):
    owner_name: str
    project_name: str
    address: str | None = None
    trades: list[TradeWindow]


# ──────────────────────────────────────────────────────────────
# Endpoints
# ──────────────────────────────────────────────────────────────

@router.get("/{token_str}")
async def get_wizard_initial(
    token_str: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Validate the URL token and return wizard initial data (global crew pool)."""
    token = await validate_token(db, token_str)
    if token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=_INVALID_TOKEN_MSG)

    # Return global crew pool (Crew has no staff-ownership FK; pool is shared)
    crews = (
        await db.execute(select(Crew).where(Crew.active.is_(True)).order_by(Crew.name))
    ).scalars().all()

    return {
        "token": token_str,
        "expires_at": token.expires_at.isoformat(),
        "prefill": token.prefill,  # 創辦人建草稿時的表單初值(可 None)
        "crews": [
            {
                "id": str(c.id),
                "name": c.name,
                "category": c.category,
                "binding_code": c.binding_code,
                "binding_status": c.binding_status.value,
            }
            for c in crews
        ],
    }


@router.post("/conflict-check")
async def conflict_check(
    body: ConflictCheckRequest,
    token: SetupToken = Depends(_get_token),
) -> dict[str, Any]:
    """Detect date-range overlaps among the submitted trades (warning only, non-blocking)."""
    conflicts: list[dict] = []

    trades = body.trades
    for i, a in enumerate(trades):
        for j, b in enumerate(trades):
            if i >= j:
                continue
            if a.date_start is None or a.date_end is None:
                continue
            if b.date_start is None or b.date_end is None:
                continue
            # overlap when intervals intersect: a.start <= b.end AND b.start <= a.end
            if a.date_start <= b.date_end and b.date_start <= a.date_end:
                conflicts.append({
                    "trade_a": a.crew_name,
                    "category_a": a.category,
                    "trade_b": b.crew_name,
                    "category_b": b.category,
                    "overlap_start": max(a.date_start, b.date_start).isoformat(),
                    "overlap_end": min(a.date_end, b.date_end).isoformat(),
                })

    return {
        "has_conflicts": bool(conflicts),
        "conflicts": conflicts,
    }


@router.post("/crews")
async def create_crew(
    body: CreateCrewRequest,
    token: SetupToken = Depends(_get_token),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a new crew and return its binding code."""
    if not body.name.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="工班名稱不得為空。")
    crew, code = await create_crew_with_code(db, body.name.strip(), body.category)
    return {
        "id": str(crew.id),
        "name": crew.name,
        "category": crew.category,
        "binding_code": code,
    }


@router.post("/submit")
async def submit_wizard(
    body: SubmitRequest,
    token: SetupToken = Depends(_get_token_for_submit),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Atomically build Client→Project→Milestones→ProjectStaff→CrewAssignment+owner code.

    Idempotent: a second call with the same (already-used) token returns the
    already-created project rather than erroring or building a duplicate.
    """
    if not body.owner_name.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="業主稱呼不得為空。")
    if not body.project_name.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="案場名稱不得為空。")

    # Conditional UPDATE: mark used — rowcount 0 means someone else already claimed it
    claimed = await consume_token(db, token)

    if not claimed:
        # Idempotent replay: return the already-created project
        await db.refresh(token)
        if token.project_id is None:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="此連結已使用，案場建立中，請稍後再試。")
        project = await db.get(Project, token.project_id)
        if project is None:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="此連結已使用，案場資料異常，請聯繫管理員。")
        client = await db.get(Client, project.client_id)
        return _completion_payload(project, client, [])

    # Build in one transaction (already inside this session)
    # 1. Client
    client = Client(name=body.owner_name.strip(), line_user_id=None)
    db.add(client)
    await db.flush()

    # 2. Project (NOT NULL client_id)
    project = Project(
        client_id=client.id,
        name=body.project_name.strip(),
        address=body.address,
        status=ProjectStatus.planning,
    )
    db.add(project)
    await db.flush()

    # 3. Milestones (DEFAULT_MILESTONES施工階段語意, no per-trade rows)
    for i, name in enumerate(DEFAULT_MILESTONES):
        db.add(Milestone(project_id=project.id, name=name, sort_order=i))
    await db.flush()

    # 4. ProjectStaff (the issuing contractor)
    db.add(ProjectStaff(project_id=project.id, staff_id=token.staff_id, role=StaffRole.contractor))
    await db.flush()

    # 5. CrewAssignment per trade
    for trade in body.trades:
        db.add(CrewAssignment(
            project_id=project.id,
            crew_id=trade.crew_id,
            crew_name=trade.crew_name,
            category=trade.category,
            date_start=trade.date_start,
            date_end=trade.date_end,
            conflict_overridden=trade.conflict_overridden,
        ))

    # 6. Owner binding code
    owner_code = await owner_binding.generate_code(db, project)

    # 7. Record project_id on the token for idempotent replay
    await db.execute(
        update(SetupToken)
        .where(SetupToken.id == token.id)
        .values(project_id=project.id)
    )

    await db.commit()
    await db.refresh(project)

    return _completion_payload(project, client, body.trades, owner_code)


def _completion_payload(
    project: Project,
    client: Client | None,
    trades: list,
    owner_code: str | None = None,
) -> dict:
    return {
        "project_id": str(project.id),
        "project_name": project.name,
        "client_name": client.name if client else None,
        "owner_binding_code": owner_code or project.owner_binding_code,
        "status": project.status.value,
    }
