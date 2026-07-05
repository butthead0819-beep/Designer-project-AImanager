"""Day-based trade-progress: increment, same-day dedupe, next-day, done, dashboard cap.

All DB tests use unique line IDs prefixed U_tp_ to avoid clashing with other test modules
and scripts/test_crew_flow.py.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""
from datetime import date, datetime, timezone

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import CrewAssignment, Milestone, Project
from app.models.staff import StaffMember, StaffRole
from app.services import line_push
from app.services.dashboard import trade_pct
from app.services.verify_handler import handle_verify_postback

_TP_CLIENT = "U_tp_client_001"
_TP_CREW   = "U_tp_crew_001"
_TP_STAFF  = "U_tp_staff_001"

# Fixed work dates (2024-06-10 and 2024-06-11); assignment covers 2024-06-08 to 2024-06-20
_D_START = date(2024, 6, 8)
_D_END   = date(2024, 6, 20)
_D1 = datetime(2024, 6, 10, 9, 0, 0, tzinfo=timezone.utc)
_D2 = datetime(2024, 6, 11, 9, 0, 0, tzinfo=timezone.utc)


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _TP_CREW))).scalar_one_or_none()
        if crew:
            await db.execute(delete(CrewReport).where(CrewReport.crew_id == crew.id))

        client = (await db.execute(select(Client).where(Client.line_user_id == _TP_CLIENT))).scalar_one_or_none()
        if client:
            projects = (await db.execute(select(Project).where(Project.client_id == client.id))).scalars().all()
            for proj in projects:
                await db.execute(delete(Milestone).where(Milestone.project_id == proj.id))
            await db.execute(delete(Project).where(Project.client_id == client.id))
            await db.execute(delete(Client).where(Client.id == client.id))

        if crew:
            await db.execute(delete(Crew).where(Crew.id == crew.id))

        staff = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _TP_STAFF))).scalar_one_or_none()
        if staff:
            await db.execute(delete(StaffMember).where(StaffMember.id == staff.id))

        await db.commit()


async def _seed_base():
    """Insert client, project, crew, staff and return their IDs."""
    async with AsyncSessionLocal() as db:
        client = Client(name="TP Client", line_user_id=_TP_CLIENT)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="TP Project")
        db.add(project)
        await db.flush()

        crew = Crew(name="TP Crew", line_user_id=_TP_CREW)
        db.add(crew)
        await db.flush()

        staff = StaffMember(name="TP Staff", role=StaffRole.contractor, line_user_id=_TP_STAFF)
        db.add(staff)
        await db.commit()

        return client.id, project.id, crew.id, staff.id


# ---------------------------------------------------------------------------
# (a) First approval increments actual_days → 1 and flips status to in_progress
# ---------------------------------------------------------------------------
async def test_first_approve_increments_and_in_progress(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="TP Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="scheduled",
                actual_days=None,
            )
            db.add(assignment)
            await db.flush()
            assignment_id = assignment.id

            report = CrewReport(
                project_id=project_id,
                crew_id=crew_id,
                photos=[],
                status=CrewReportStatus.pending_review,
                created_at=_D1,
            )
            db.add(report)
            await db.commit()
            report_id = str(report.id)

        async with AsyncSessionLocal() as db:
            staff_row = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _TP_STAFF))).scalar_one()
            await handle_verify_postback(db, staff_row, "approve", report_id)

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.actual_days == 1, f"expected actual_days=1, got {a.actual_days}"
            assert a.status == "in_progress", f"expected in_progress, got {a.status!r}"

        owner_msgs = [c for c in push_calls if c["to"] == _TP_CLIENT]
        assert owner_msgs, "owner not notified"
        text = owner_msgs[0]["messages"][0]["text"]
        assert "第" in text and "預計" in text, f"day context missing: {text!r}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (b) Second approved report on the same date must NOT increment again
# ---------------------------------------------------------------------------
async def test_same_day_second_approve_no_double_count(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="TP Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=1,          # already incremented by first day
            )
            db.add(assignment)
            await db.flush()
            assignment_id = assignment.id

            # First report: already approved (simulates an earlier same-day approval)
            report1 = CrewReport(
                project_id=project_id,
                crew_id=crew_id,
                photos=[],
                status=CrewReportStatus.approved,
                created_at=_D1,
            )
            db.add(report1)
            await db.flush()

            # Second report: pending, same work date
            report2 = CrewReport(
                project_id=project_id,
                crew_id=crew_id,
                photos=[],
                status=CrewReportStatus.pending_review,
                created_at=_D1,
            )
            db.add(report2)
            await db.commit()
            report2_id = str(report2.id)

        async with AsyncSessionLocal() as db:
            staff_row = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _TP_STAFF))).scalar_one()
            await handle_verify_postback(db, staff_row, "approve", report2_id)

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.actual_days == 1, f"double-count detected: actual_days={a.actual_days}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (c) Next-day report increments again
# ---------------------------------------------------------------------------
async def test_next_day_approve_increments_again(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="TP Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=1,
            )
            db.add(assignment)
            await db.flush()
            assignment_id = assignment.id

            # Day-1 report: already approved
            report1 = CrewReport(
                project_id=project_id,
                crew_id=crew_id,
                photos=[],
                status=CrewReportStatus.approved,
                created_at=_D1,
            )
            db.add(report1)
            await db.flush()

            # Day-2 report: pending
            report2 = CrewReport(
                project_id=project_id,
                crew_id=crew_id,
                photos=[],
                status=CrewReportStatus.pending_review,
                created_at=_D2,
            )
            db.add(report2)
            await db.commit()
            report2_id = str(report2.id)

        async with AsyncSessionLocal() as db:
            staff_row = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _TP_STAFF))).scalar_one()
            await handle_verify_postback(db, staff_row, "approve", report2_id)

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.actual_days == 2, f"expected actual_days=2, got {a.actual_days}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (d) approve_complete sets matched assignment status = done
# ---------------------------------------------------------------------------
async def test_approve_complete_sets_done(monkeypatch):
    await _cleanup()

    async def _rec(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _rec)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="TP Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=2,
            )
            db.add(assignment)
            await db.flush()
            assignment_id = assignment.id

            report = CrewReport(
                project_id=project_id,
                crew_id=crew_id,
                photos=[],
                status=CrewReportStatus.pending_review,
                created_at=_D2,
            )
            db.add(report)
            await db.commit()
            report_id = str(report.id)

        async with AsyncSessionLocal() as db:
            staff_row = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _TP_STAFF))).scalar_one()
            await handle_verify_postback(db, staff_row, "approve_complete", report_id)

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.status == "done", f"expected done, got {a.status!r}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (e) No matching assignment — approval completes without error, owner notified
# ---------------------------------------------------------------------------
async def test_no_assignment_no_error(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        _, project_id, crew_id, _ = await _seed_base()
        # Intentionally no CrewAssignment created

        async with AsyncSessionLocal() as db:
            report = CrewReport(
                project_id=project_id,
                crew_id=crew_id,
                photos=[],
                status=CrewReportStatus.pending_review,
                created_at=_D1,
            )
            db.add(report)
            await db.commit()
            report_id = str(report.id)

        async with AsyncSessionLocal() as db:
            staff_row = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _TP_STAFF))).scalar_one()
            # Must not raise
            await handle_verify_postback(db, staff_row, "approve", report_id)

        owner_msgs = [c for c in push_calls if c["to"] == _TP_CLIENT]
        assert owner_msgs, "owner should still be notified even when no assignment matched"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (f) trade_pct: not-done overrun caps at 99; done returns 100
# ---------------------------------------------------------------------------
class _A:
    """Minimal stand-in for a CrewAssignment."""
    def __init__(self, status, actual_days, date_start, date_end):
        self.status = status
        self.actual_days = actual_days
        self.date_start = date_start
        self.date_end = date_end


def test_trade_pct_overrun_not_done_capped_at_99():
    a = _A("in_progress", 15, date(2024, 1, 1), date(2024, 1, 10))  # 10 planned, 15 actual
    assert trade_pct(a) == 99, f"expected 99, got {trade_pct(a)}"


def test_trade_pct_done_returns_100():
    a = _A("done", 10, date(2024, 1, 1), date(2024, 1, 10))
    assert trade_pct(a) == 100, f"expected 100, got {trade_pct(a)}"
