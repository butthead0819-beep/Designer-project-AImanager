"""HTTP-layer regression for setup-wizard submit idempotency.

break_sim3 G7 verified consume_token's conditional UPDATE at the SERVICE layer,
but the live path failed: the submit token dependency rejected an already-used
token with 401 BEFORE the handler's replay branch ran — so a timeout-retry saw
「連結已失效」 instead of the existing project, risking a duplicate case on re-open.
This test drives the REAL endpoint (dependency + handler) twice with the same
token and asserts the second call replays the same project, not 401.
"""
import uuid

import httpx
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.main import app
from app.models.client import Client
from app.models.project import CrewAssignment, Milestone, Project
from app.models.project_staff import ProjectStaff
from app.models.setup_token import SetupToken
from app.models.staff import StaffMember, StaffRole
from app.services import setup_wizard

_TAG = "IDMP_" + uuid.uuid4().hex[:6]


async def _cleanup(staff_id=None):
    async with AsyncSessionLocal() as db:
        projs = (await db.execute(select(Project).where(Project.name.like(f"{_TAG}%")))).scalars().all()
        for p in projs:
            await db.execute(delete(CrewAssignment).where(CrewAssignment.project_id == p.id))
            await db.execute(delete(Milestone).where(Milestone.project_id == p.id))
            await db.execute(delete(ProjectStaff).where(ProjectStaff.project_id == p.id))
            await db.execute(delete(SetupToken).where(SetupToken.project_id == p.id))
            await db.execute(delete(Project).where(Project.id == p.id))
        if staff_id:
            await db.execute(delete(SetupToken).where(SetupToken.staff_id == staff_id))
            await db.execute(delete(StaffMember).where(StaffMember.id == staff_id))
        await db.execute(delete(Client).where(Client.name.like(f"{_TAG}%")))
        await db.commit()


async def test_submit_replay_returns_same_project_not_401():
    await _cleanup()
    async with AsyncSessionLocal() as db:
        staff = StaffMember(name=f"{_TAG}統包", role=StaffRole.contractor, line_user_id=f"U{_TAG}")
        db.add(staff); await db.flush()
        tok = await setup_wizard.issue_setup_token(db, staff)
        token_str, staff_id = tok.token, staff.id
        await db.commit()

    body = {
        "owner_name": f"{_TAG}業主", "project_name": f"{_TAG}案", "address": None,
        "trades": [{"crew_id": None, "crew_name": f"{_TAG}水電", "category": "水電",
                    "date_start": "2026-08-01", "date_end": "2026-08-05", "conflict_overridden": False}],
    }
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            r1 = await c.post("/setup/submit", json=body, headers={"X-Setup-Token": token_str})
            r2 = await c.post("/setup/submit", json=body, headers={"X-Setup-Token": token_str})

        assert r1.status_code == 200, r1.text
        pid1 = r1.json()["project_id"]
        # Replay with the now-used token must NOT 401 — it replays the same project.
        assert r2.status_code == 200, f"replay should return existing project, got {r2.status_code}: {r2.text}"
        assert r2.json()["project_id"] == pid1, "replay built or returned a different project"

        # Exactly one project exists for this tag (no duplicate).
        async with AsyncSessionLocal() as db:
            n = len((await db.execute(select(Project).where(Project.name.like(f"{_TAG}%")))).scalars().all())
        assert n == 1, f"expected exactly 1 project, found {n}"

        # ── allow_used must still block VOIDED (only 'used' is permitted for replay) ──
        async with AsyncSessionLocal() as db:
            from datetime import datetime, timezone
            staff2 = StaffMember(name=f"{_TAG}統包2", role=StaffRole.contractor, line_user_id=f"U{_TAG}2")
            db.add(staff2); await db.flush()
            tok2 = await setup_wizard.issue_setup_token(db, staff2)
            tok2.voided_at = datetime.now(timezone.utc)
            token2, staff_id2 = tok2.token, staff2.id
            await db.commit()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            rv = await c.post("/setup/submit", json={"owner_name": f"{_TAG}業", "project_name": f"{_TAG}案X", "trades": []},
                              headers={"X-Setup-Token": token2})
        assert rv.status_code == 401, f"voided token must be rejected, got {rv.status_code}"
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SetupToken).where(SetupToken.staff_id == staff_id2))
            await db.execute(delete(StaffMember).where(StaffMember.id == staff_id2))
            await db.commit()
    finally:
        await _cleanup(staff_id)
