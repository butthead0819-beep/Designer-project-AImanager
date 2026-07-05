"""Dependency+handler regression for setup-wizard submit idempotency.

break_sim3 G7 verified consume_token's conditional UPDATE at the SERVICE layer,
but the live path failed: the submit token dependency rejected an already-used
token with 401 BEFORE the handler's replay branch ran — so a timeout-retry saw
「連結已失效」 instead of the existing project, risking a duplicate case on re-open.

This drives the exact seam that broke — the submit token DEPENDENCY plus the
handler — without the full ASGI stack (which flakes the asyncpg pool under the
session-scoped loop). It asserts a used token still resolves for submit and
replays the same project, while voided/expired stay rejected.
"""
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.project import CrewAssignment, Milestone, Project
from app.models.project_staff import ProjectStaff
from app.models.setup_token import SetupToken
from app.models.staff import StaffMember, StaffRole
from app.routers.setup_wizard import SubmitRequest, TradeWindow, _get_token, _get_token_for_submit, submit_wizard
from app.services import setup_wizard

_TAG = "IDMP_" + uuid.uuid4().hex[:6]


async def _cleanup(*staff_ids):
    async with AsyncSessionLocal() as db:
        projs = (await db.execute(select(Project).where(Project.name.like(f"{_TAG}%")))).scalars().all()
        for p in projs:
            await db.execute(delete(CrewAssignment).where(CrewAssignment.project_id == p.id))
            await db.execute(delete(Milestone).where(Milestone.project_id == p.id))
            await db.execute(delete(ProjectStaff).where(ProjectStaff.project_id == p.id))
            await db.execute(delete(SetupToken).where(SetupToken.project_id == p.id))
            await db.execute(delete(Project).where(Project.id == p.id))
        for sid in staff_ids:
            await db.execute(delete(SetupToken).where(SetupToken.staff_id == sid))
            await db.execute(delete(StaffMember).where(StaffMember.id == sid))
        await db.execute(delete(Client).where(Client.name.like(f"{_TAG}%")))
        await db.commit()


def _body():
    return SubmitRequest(
        owner_name=f"{_TAG}業主", project_name=f"{_TAG}案", address=None,
        trades=[TradeWindow(crew_id=None, crew_name=f"{_TAG}水電", category="水電",
                            date_start="2026-08-01", date_end="2026-08-05", conflict_overridden=False)],
    )


async def test_submit_replay_returns_same_project_not_401():
    await engine.dispose()  # fresh pool on the current loop (session-loop pattern from sims)
    await _cleanup()
    staff_id = None
    try:
        async with AsyncSessionLocal() as db:
            staff = StaffMember(name=f"{_TAG}統包", role=StaffRole.contractor, line_user_id=f"U{_TAG}")
            db.add(staff); await db.flush()
            tok = await setup_wizard.issue_setup_token(db, staff)
            token_str, staff_id = tok.token, staff.id
            await db.commit()

        # First submit: dependency resolves the fresh token, handler builds the project.
        async with AsyncSessionLocal() as db:
            t1 = await _get_token_for_submit(x_setup_token=token_str, db=db)
            r1 = await submit_wizard(body=_body(), token=t1, db=db)
        pid1 = r1["project_id"]

        # Replay: token is now USED. The submit dependency must STILL resolve it
        # (validate_token_allow_used) so the handler replays the same project — not 401.
        async with AsyncSessionLocal() as db:
            t2 = await _get_token_for_submit(x_setup_token=token_str, db=db)  # must not raise
            r2 = await submit_wizard(body=_body(), token=t2, db=db)
        assert r2["project_id"] == pid1, "replay built or returned a different project"

        # And the STRICT dependency (used by other endpoints) DOES reject the used token.
        async with AsyncSessionLocal() as db:
            raised = False
            try:
                await _get_token(x_setup_token=token_str, db=db)
            except HTTPException as e:
                raised = e.status_code == 401
            assert raised, "strict _get_token should still 401 a used token"

        # Exactly one project — no duplicate.
        async with AsyncSessionLocal() as db:
            n = len((await db.execute(select(Project).where(Project.name.like(f"{_TAG}%")))).scalars().all())
        assert n == 1, f"expected exactly 1 project, found {n}"
    finally:
        await _cleanup(staff_id)


async def test_submit_dependency_rejects_voided_token():
    """allow_used must still block VOIDED (only 'used' is permitted for replay)."""
    await engine.dispose()
    await _cleanup()
    staff_id = None
    try:
        async with AsyncSessionLocal() as db:
            staff = StaffMember(name=f"{_TAG}統包2", role=StaffRole.contractor, line_user_id=f"U{_TAG}2")
            db.add(staff); await db.flush()
            tok = await setup_wizard.issue_setup_token(db, staff)
            tok.voided_at = datetime.now(timezone.utc)
            token_str, staff_id = tok.token, staff.id
            await db.commit()

        async with AsyncSessionLocal() as db:
            raised = False
            try:
                await _get_token_for_submit(x_setup_token=token_str, db=db)
            except HTTPException as e:
                raised = e.status_code == 401
            assert raised, "voided token must be rejected even by the submit dependency"
    finally:
        await _cleanup(staff_id)
