"""Tests for /api/crew-reports: list + approve + reject + reviewer-fallback.

Async tests (asyncio_mode=auto, function-scoped event loops per test).
_seed() disposes the engine pool first to discard zombie asyncpg connections
from the previous test's now-closed loop (same pattern as test_verify_handler.py).
line_push.push_messages is monkeypatched so no real Line calls are made.
Unique line IDs avoid clashing with test_crew_flow / test_verify_handler constants.
"""

import pytest
import httpx
from sqlalchemy import delete, select

from app.auth import require_user
from app.database import AsyncSessionLocal, engine
from app.main import app
from app.models.client import Client
from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import Milestone, Project
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.services import crew_handler, line_push

_CLIENT_LINE_ID = "U_crtest_client_002"
_CREW_LINE_ID   = "U_crtest_crew_002"

# Populated by _seed(), cleared by _cleanup().
_ids: dict = {}


@pytest.fixture(autouse=True)
def _allow_demo_auth():
    """Override require_user so these tests pass even when SUPABASE_URL is set."""
    app.dependency_overrides[require_user] = lambda: None
    yield
    app.dependency_overrides.pop(require_user, None)


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        if "report_id" in _ids:
            await db.execute(delete(CrewReport).where(CrewReport.id == _ids["report_id"]))
        if "milestone_id" in _ids:
            await db.execute(delete(Milestone).where(Milestone.id == _ids["milestone_id"]))
        if "project_id" in _ids:
            await db.execute(delete(Project).where(Project.id == _ids["project_id"]))
        if "client_id" in _ids:
            await db.execute(delete(Client).where(Client.id == _ids["client_id"]))
        if "crew_id" in _ids:
            await db.execute(delete(Crew).where(Crew.id == _ids["crew_id"]))
        if "staff_id" in _ids:
            await db.execute(delete(StaffMember).where(StaffMember.id == _ids["staff_id"]))
        await db.commit()
    await engine.dispose()
    _ids.clear()


async def _seed() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        client = Client(name="CR Test Client", line_user_id=_CLIENT_LINE_ID)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="CR Test Project")
        db.add(project)
        await db.flush()

        milestone = Milestone(project_id=project.id, name="泥作測試", sort_order=1, photos=[])
        db.add(milestone)
        await db.flush()

        crew = Crew(name="CR Test Crew", line_user_id=_CREW_LINE_ID)
        db.add(crew)
        await db.flush()

        # Reviewer WITHOUT line_user_id: forces staff_id-fallback + direct-dispatch reject branch.
        staff = StaffMember(
            name="CR Test Staff",
            role=StaffRole.contractor,
            line_user_id=None,
        )
        db.add(staff)
        await db.flush()

        report = CrewReport(
            project_id=project.id,
            crew_id=crew.id,
            milestone_id=milestone.id,
            photos=["https://example.com/cr_photo1.jpg"],
            status=CrewReportStatus.pending_review,
        )
        db.add(report)
        await db.commit()

        _ids["client_id"] = client.id
        _ids["project_id"] = project.id
        _ids["milestone_id"] = milestone.id
        _ids["crew_id"] = crew.id
        _ids["staff_id"] = staff.id
        _ids["report_id"] = report.id


async def test_list_crew_reports(monkeypatch):
    """GET ?status=pending_review returns the seeded report with required triage fields."""
    push_calls: list = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    await _seed()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/crew-reports", params={"status": "pending_review"})
        assert resp.status_code == 200
        data = resp.json()
        row = next((r for r in data if r["id"] == str(_ids["report_id"])), None)
        assert row is not None, f"seeded report not in list response: {data}"
        assert row["project_name"] == "CR Test Project"
        assert row["crew_name"] == "CR Test Crew"
        assert row["milestone_name"] == "泥作測試"
        assert "https://example.com/cr_photo1.jpg" in row["photos"]
        assert row["status"] == "pending_review"
        assert row["created_at"] is not None
    finally:
        await _cleanup()


async def test_approve_report_complete(monkeypatch):
    """POST approve with complete=true -> approved, milestone updated, owner pushed."""
    push_calls: list = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    await _seed()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/crew-reports/{_ids['report_id']}/approve",
                json={"complete": True, "staff_id": str(_ids["staff_id"])},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "approved"
        assert body["mark_completed"] is True

        async with AsyncSessionLocal() as db:
            report = await db.get(CrewReport, _ids["report_id"])
            assert report.status == CrewReportStatus.approved
            assert report.mark_completed is True
            milestone = await db.get(Milestone, _ids["milestone_id"])
            assert milestone.actual_date is not None
            assert "https://example.com/cr_photo1.jpg" in milestone.photos

        owner_calls = [c for c in push_calls if c["to"] == _CLIENT_LINE_ID]
        assert owner_calls, f"owner not notified. All push_calls: {push_calls}"
    finally:
        await _cleanup()


async def test_reject_report(monkeypatch):
    """POST reject -> report rejected, reason stored, crew pushed."""
    push_calls: list = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    await _seed()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/crew-reports/{_ids['report_id']}/reject",
                json={"reason": "防水沒做滿,請補做", "staff_id": str(_ids["staff_id"])},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "rejected"
        assert body["reject_reason"] == "防水沒做滿,請補做"

        async with AsyncSessionLocal() as db:
            report = await db.get(CrewReport, _ids["report_id"])
            assert report.status == CrewReportStatus.rejected
            assert report.reject_reason == "防水沒做滿,請補做"

        crew_calls = [c for c in push_calls if c["to"] == _CREW_LINE_ID]
        assert crew_calls, f"crew not notified. All push_calls: {push_calls}"
    finally:
        await _cleanup()


async def test_reviewer_fallback_no_staff(monkeypatch):
    """POST approve/reject with no resolvable reviewer returns 422."""
    push_calls: list = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    await _seed()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Demo mode: current_staff=None, and no staff_id provided -> 422
            resp = await client.post(
                f"/api/crew-reports/{_ids['report_id']}/approve",
                json={"complete": False},
            )
        assert resp.status_code == 422
    finally:
        await _cleanup()


# ---------- _notify_staff scoping tests ----------

_NS_STAFF_A_LINE = "U_crtest_nstf_a_001"
_NS_STAFF_B_LINE = "U_crtest_nstf_b_001"
_NS_CREW_LINE    = "U_crtest_ncrew_001"
_notify_ids: dict = {}


async def _seed_notify() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        client = Client(name="NS Test Client")
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="NS Test Project")
        db.add(project)
        await db.flush()

        crew = Crew(name="NS Test Crew", line_user_id=_NS_CREW_LINE)
        db.add(crew)
        await db.flush()

        staff_a = StaffMember(name="NS Staff A", role=StaffRole.contractor, line_user_id=_NS_STAFF_A_LINE)
        db.add(staff_a)
        await db.flush()

        staff_b = StaffMember(name="NS Staff B", role=StaffRole.contractor, line_user_id=_NS_STAFF_B_LINE)
        db.add(staff_b)
        await db.flush()

        report = CrewReport(
            project_id=project.id, crew_id=crew.id,
            photos=[], status=CrewReportStatus.pending_review,
        )
        db.add(report)
        await db.commit()

        _notify_ids["client_id"] = client.id
        _notify_ids["project_id"] = project.id
        _notify_ids["crew_id"] = crew.id
        _notify_ids["staff_a_id"] = staff_a.id
        _notify_ids["staff_b_id"] = staff_b.id
        _notify_ids["report_id"] = report.id


async def _cleanup_notify() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        if "report_id" in _notify_ids:
            await db.execute(delete(CrewReport).where(CrewReport.id == _notify_ids["report_id"]))
        if "project_id" in _notify_ids:
            await db.execute(delete(ProjectStaff).where(ProjectStaff.project_id == _notify_ids["project_id"]))
            await db.execute(delete(Project).where(Project.id == _notify_ids["project_id"]))
        if "client_id" in _notify_ids:
            await db.execute(delete(Client).where(Client.id == _notify_ids["client_id"]))
        if "staff_a_id" in _notify_ids:
            await db.execute(delete(StaffMember).where(StaffMember.id == _notify_ids["staff_a_id"]))
        if "staff_b_id" in _notify_ids:
            await db.execute(delete(StaffMember).where(StaffMember.id == _notify_ids["staff_b_id"]))
        if "crew_id" in _notify_ids:
            await db.execute(delete(Crew).where(Crew.id == _notify_ids["crew_id"]))
        await db.commit()
    await engine.dispose()
    _notify_ids.clear()


async def test_notify_staff_scoped_to_project(monkeypatch):
    """_notify_staff pushes ONLY to ProjectStaff-assigned staff when the project has assignments."""
    push_calls: list = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    await _seed_notify()
    try:
        async with AsyncSessionLocal() as db:
            ps = ProjectStaff(
                project_id=_notify_ids["project_id"],
                staff_id=_notify_ids["staff_a_id"],
                role=StaffRole.contractor,
            )
            db.add(ps)
            await db.commit()

            report = await db.get(CrewReport, _notify_ids["report_id"])
            project = await db.get(Project, _notify_ids["project_id"])
            the_crew = await db.get(Crew, _notify_ids["crew_id"])
            await crew_handler._notify_staff(db, report, project, the_crew, None)

        pushed_to = {c["to"] for c in push_calls}
        assert _NS_STAFF_A_LINE in pushed_to, f"Assigned staff A not notified. pushed_to={pushed_to}"
        assert _NS_STAFF_B_LINE not in pushed_to, f"Unassigned staff B should NOT be notified. pushed_to={pushed_to}"
    finally:
        await _cleanup_notify()


async def test_notify_staff_fallback_when_no_project_staff(monkeypatch):
    """_notify_staff falls back to all active Line-bound staff when project has no ProjectStaff rows."""
    push_calls: list = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)
    await _seed_notify()
    try:
        async with AsyncSessionLocal() as db:
            report = await db.get(CrewReport, _notify_ids["report_id"])
            project = await db.get(Project, _notify_ids["project_id"])
            the_crew = await db.get(Crew, _notify_ids["crew_id"])
            await crew_handler._notify_staff(db, report, project, the_crew, None)

        pushed_to = {c["to"] for c in push_calls}
        assert _NS_STAFF_A_LINE in pushed_to, f"Staff A not notified in fallback. pushed_to={pushed_to}"
        assert _NS_STAFF_B_LINE in pushed_to, f"Staff B not notified in fallback. pushed_to={pushed_to}"
    finally:
        await _cleanup_notify()
