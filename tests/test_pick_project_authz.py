"""A13: handle_pick_project authorization gate — refused-not-assigned and allowed-assigned.

asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
Unique line IDs prefixed U_ppauthz_ to avoid cross-test contamination.
"""
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import BindingStatus, Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.pending_comms import PendingComm
from app.models.project import CrewAssignment, Project
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.services import line_push
from app.services.crew_handler import handle_pick_project

_CREW_LINE    = "U_ppauthz_crew_001"
_STAFF_LINE   = "U_ppauthz_staff_001"
_CLIENT_LINE  = "U_ppauthz_client_001"

_TODAY   = date.today()
_D_START = _TODAY - timedelta(days=3)
_D_END   = _TODAY + timedelta(days=7)
# date range that explicitly excludes today
_PAST_END = _TODAY - timedelta(days=1)


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PendingComm).where(PendingComm.line_user_id == _CREW_LINE))

        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LINE))).scalar_one_or_none()
        if crew:
            await db.execute(delete(CrewAssignment).where(CrewAssignment.crew_id == crew.id))
            await db.execute(delete(CrewReport).where(CrewReport.crew_id == crew.id))

        client = (await db.execute(select(Client).where(Client.line_user_id == _CLIENT_LINE))).scalar_one_or_none()
        if client:
            projects = (await db.execute(select(Project).where(Project.client_id == client.id))).scalars().all()
            for proj in projects:
                await db.execute(delete(ProjectStaff).where(ProjectStaff.project_id == proj.id))
            await db.execute(delete(Project).where(Project.client_id == client.id))
            await db.execute(delete(Client).where(Client.id == client.id))

        if crew:
            await db.execute(delete(Crew).where(Crew.id == crew.id))

        staff = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _STAFF_LINE))).scalar_one_or_none()
        if staff:
            await db.execute(delete(StaffMember).where(StaffMember.id == staff.id))

        await db.commit()


async def _seed():
    """Seed crew, staff, client, two projects, one today-covering assignment. Return IDs."""
    async with AsyncSessionLocal() as db:
        client = Client(name="PPAuthz Client", line_user_id=_CLIENT_LINE)
        db.add(client)
        await db.flush()

        project_assigned = Project(client_id=client.id, name="PPAuthz Assigned Project")
        project_unassigned = Project(client_id=client.id, name="PPAuthz Unassigned Project")
        db.add(project_assigned)
        db.add(project_unassigned)
        await db.flush()

        crew = Crew(name="PPAuthz Crew", line_user_id=_CREW_LINE, binding_status=BindingStatus.active)
        db.add(crew)
        await db.flush()

        staff = StaffMember(name="PPAuthz Staff", role=StaffRole.contractor, line_user_id=_STAFF_LINE, active=True)
        db.add(staff)
        await db.flush()

        # Only project_assigned has a today-covering assignment
        assignment = CrewAssignment(
            project_id=project_assigned.id,
            crew_id=crew.id,
            crew_name="PPAuthz Crew",
            date_start=_D_START,
            date_end=_D_END,
            status="in_progress",
        )
        db.add(assignment)

        # project_unassigned: assignment with dates that exclude today (past)
        old_assignment = CrewAssignment(
            project_id=project_unassigned.id,
            crew_id=crew.id,
            crew_name="PPAuthz Crew",
            date_start=_D_START - timedelta(days=10),
            date_end=_PAST_END,
            status="done",
        )
        db.add(old_assignment)

        await db.commit()
        return crew.id, project_assigned.id, project_unassigned.id, assignment.id


# ---------------------------------------------------------------------------
# A13 refused: picking a project the crew is NOT assigned to today is blocked
# ---------------------------------------------------------------------------
async def test_a13_refused_not_assigned(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        crew_id, project_assigned_id, project_unassigned_id, _ = await _seed()

        async with AsyncSessionLocal() as db:
            # Seed an awaiting_project report
            report = CrewReport(
                crew_id=crew_id,
                photos=["https://placehold.co/test"],
                status=CrewReportStatus.awaiting_project,
            )
            db.add(report)
            await db.commit()
            report_id = report.id

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LINE))).scalar_one()
            msgs = await handle_pick_project(db, crew, str(report_id), str(project_unassigned_id))

        assert len(msgs) >= 1, f"expected at least one reply message, got {msgs}"
        reply_text = msgs[0].get("text", "")
        assert "沒有今日派工" in reply_text, f"expected refusal message, got: {reply_text!r}"

        # Report must remain awaiting_project with project_id=None
        async with AsyncSessionLocal() as db:
            r = await db.get(CrewReport, report_id)
            assert r.status == CrewReportStatus.awaiting_project, f"expected awaiting_project, got {r.status}"
            assert r.project_id is None, f"expected project_id=None, got {r.project_id}"

        # No staff push should have occurred
        assert push_calls == [], f"expected no staff push on refusal, got {push_calls}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# A13 allowed: picking the project the crew IS assigned to today succeeds
# ---------------------------------------------------------------------------
async def test_a13_allowed_assigned(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        crew_id, project_assigned_id, project_unassigned_id, assignment_id = await _seed()

        async with AsyncSessionLocal() as db:
            report = CrewReport(
                crew_id=crew_id,
                photos=["https://placehold.co/test"],
                status=CrewReportStatus.awaiting_project,
            )
            db.add(report)
            await db.commit()
            report_id = report.id

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LINE))).scalar_one()
            msgs = await handle_pick_project(db, crew, str(report_id), str(project_assigned_id))

        assert len(msgs) >= 1, f"expected reply messages, got {msgs}"
        first_text = msgs[0].get("text", "")
        assert "驗證" in first_text, f"expected '驗證' in first message, got: {first_text!r}"

        # ETC ask should be included when crew has line_user_id
        assert len(msgs) >= 2, f"expected ETC ask as second message, got {msgs}"
        second_text = msgs[1].get("text", "")
        assert "還要" in second_text, f"expected '還要' in ETC ask, got: {second_text!r}"

        # Report must be finalized
        async with AsyncSessionLocal() as db:
            r = await db.get(CrewReport, report_id)
            assert r.project_id == project_assigned_id, f"expected project_id={project_assigned_id}, got {r.project_id}"
            assert r.status == CrewReportStatus.pending_review, f"expected pending_review, got {r.status}"

        # PendingComm of kind 'crew_etc' should be set for the crew
        async with AsyncSessionLocal() as db:
            row = (await db.execute(
                select(PendingComm).where(
                    PendingComm.line_user_id == _CREW_LINE,
                    PendingComm.kind == "crew_etc",
                )
            )).scalar_one_or_none()
            assert row is not None, "PendingComm 'crew_etc' not set after allowed pick_project"
            assert row.ref_id == str(assignment_id), f"ref_id mismatch: {row.ref_id!r} != {str(assignment_id)!r}"
    finally:
        await _cleanup()
