"""DB-backed regression test: owner notification is sent after crew report approval.

Requires Postgres running (same as test_pending_comms.py and scripts/test_crew_flow.py).
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import Milestone, Project
from app.models.staff import StaffMember, StaffRole
from app.services import line_push
from app.services.verify_handler import apply_reject_reason, handle_verify_postback

# Unique IDs to avoid clashing with scripts/test_crew_flow.py constants
_CLIENT_LINE_ID = "U_vh_test_client_001"
_CREW_LINE_ID   = "U_vh_test_crew_001"
_STAFF_LINE_ID  = "U_vh_test_staff_001"

_CREW_LINE_ID_REJECT = "U_vh_test_crew_rej_001"


async def _cleanup() -> None:
    # Dispose first to discard any pool connections from a previous event loop
    # (avoids "Future attached to a different loop" when test ordering varies).
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LINE_ID))).scalar_one_or_none()
        if crew:
            await db.execute(delete(CrewReport).where(CrewReport.crew_id == crew.id))

        client = (await db.execute(select(Client).where(Client.line_user_id == _CLIENT_LINE_ID))).scalar_one_or_none()
        if client:
            projects = (await db.execute(select(Project).where(Project.client_id == client.id))).scalars().all()
            for proj in projects:
                await db.execute(delete(Milestone).where(Milestone.project_id == proj.id))
            await db.execute(delete(Project).where(Project.client_id == client.id))
            await db.execute(delete(Client).where(Client.id == client.id))

        if crew:
            await db.execute(delete(Crew).where(Crew.id == crew.id))

        staff = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _STAFF_LINE_ID))).scalar_one_or_none()
        if staff:
            await db.execute(delete(StaffMember).where(StaffMember.id == staff.id))

        await db.commit()


async def test_owner_notified_after_approval(monkeypatch):
    """After approve postback, owner's line_user_id must receive a push — the regression."""
    await _cleanup()

    push_calls = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)

    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="VH Test Client", line_user_id=_CLIENT_LINE_ID)
            db.add(client)
            await db.flush()

            project = Project(client_id=client.id, name="VH Test Project")
            db.add(project)
            await db.flush()

            milestone = Milestone(project_id=project.id, name="泥作", sort_order=1, photos=[])
            db.add(milestone)
            await db.flush()

            crew = Crew(name="VH Test Crew", line_user_id=_CREW_LINE_ID)
            db.add(crew)
            await db.flush()

            staff = StaffMember(
                name="VH Test Staff",
                role=StaffRole.contractor,
                line_user_id=_STAFF_LINE_ID,
            )
            db.add(staff)
            await db.flush()

            report = CrewReport(
                project_id=project.id,
                crew_id=crew.id,
                milestone_id=milestone.id,
                photos=["https://example.com/photo1.jpg"],
                status=CrewReportStatus.pending_review,
            )
            db.add(report)
            await db.commit()

            report_id = str(report.id)

        async with AsyncSessionLocal() as db:
            staff_row = (
                await db.execute(
                    select(StaffMember).where(StaffMember.line_user_id == _STAFF_LINE_ID)
                )
            ).scalar_one()

            await handle_verify_postback(db, staff_row, "approve", report_id)

        # Owner must have received a push
        owner_calls = [c for c in push_calls if c["to"] == _CLIENT_LINE_ID]
        assert owner_calls, (
            f"line_push.push_messages was never called for the client's line_user_id "
            f"({_CLIENT_LINE_ID}). Owner notification regression is NOT fixed. "
            f"All push_calls: {push_calls}"
        )

        # Confirm report is approved in DB
        async with AsyncSessionLocal() as db:
            approved = (await db.execute(select(CrewReport).where(CrewReport.id == report_id))).scalar_one()
            assert approved.status == CrewReportStatus.approved

    finally:
        await _cleanup()


async def _cleanup_reject_fallback() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LINE_ID_REJECT))).scalar_one_or_none()
        if crew:
            await db.execute(delete(CrewReport).where(CrewReport.crew_id == crew.id))
            await db.execute(delete(Crew).where(Crew.id == crew.id))
        await db.commit()


async def test_reject_notice_fallback_stage(monkeypatch):
    """apply_reject_reason with no milestone sends '現場回報', never an empty '「」'."""
    await _cleanup_reject_fallback()
    push_calls: list = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)

    try:
        async with AsyncSessionLocal() as db:
            crew = Crew(name="VH Reject Fallback Crew", line_user_id=_CREW_LINE_ID_REJECT)
            db.add(crew)
            await db.flush()

            report = CrewReport(
                crew_id=crew.id,
                photos=[],
                status=CrewReportStatus.rejected,
                milestone_id=None,
            )
            db.add(report)
            await db.commit()
            report_id = str(report.id)

        async with AsyncSessionLocal() as db:
            report = await db.get(CrewReport, report_id)
            await apply_reject_reason(db, report, "測試退回原因")

        crew_calls = [c for c in push_calls if c["to"] == _CREW_LINE_ID_REJECT]
        assert crew_calls, f"crew not notified. push_calls={push_calls}"
        text = crew_calls[0]["messages"][0]["text"]
        assert "現場回報" in text, f"Expected '現場回報' in reject notice text: {text!r}"
        assert "「」" not in text, f"Empty '「」' found in reject notice text: {text!r}"
    finally:
        await _cleanup_reject_fallback()
