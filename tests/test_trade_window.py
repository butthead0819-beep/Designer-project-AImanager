"""Trade open-window gating: reportability = [date_start, status!=done).

Tests U_win_ prefix to avoid clashing with other test modules.
asyncio_mode=auto (pyproject.toml) — no decorator needed.
"""
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.pending_comms import PendingComm
from app.models.project import CrewAssignment, Project
from app.models.staff import StaffMember, StaffRole
from app.repositories.pending_comms import pop_pending, set_pending
from app.services import line_push
from app.services.crew_handler import handle_crew_image, handle_crew_text, handle_pick_project

_WIN_CLIENT = "U_win_client_001"
_WIN_CREW   = "U_win_crew_001"
_WIN_STAFF  = "U_win_staff_001"

_TODAY = date.today()


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PendingComm).where(PendingComm.line_user_id == _WIN_CREW))

        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one_or_none()
        if crew:
            await db.execute(delete(CrewReport).where(CrewReport.crew_id == crew.id))

        client = (await db.execute(select(Client).where(Client.line_user_id == _WIN_CLIENT))).scalar_one_or_none()
        if client:
            projects = (await db.execute(select(Project).where(Project.client_id == client.id))).scalars().all()
            for proj in projects:
                await db.execute(delete(CrewAssignment).where(CrewAssignment.project_id == proj.id))
            await db.execute(delete(Project).where(Project.client_id == client.id))
            await db.execute(delete(Client).where(Client.id == client.id))

        if crew:
            await db.execute(delete(Crew).where(Crew.id == crew.id))

        staff = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _WIN_STAFF))).scalar_one_or_none()
        if staff:
            await db.execute(delete(StaffMember).where(StaffMember.id == staff.id))

        await db.commit()


async def _seed_base():
    """Insert client, project, crew, staff; return their IDs."""
    async with AsyncSessionLocal() as db:
        client = Client(name="WIN Client", line_user_id=_WIN_CLIENT)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="WIN Project")
        db.add(project)
        await db.flush()

        crew = Crew(name="WIN Crew", category="水電", line_user_id=_WIN_CREW)
        db.add(crew)
        await db.flush()

        staff = StaffMember(name="WIN Staff", role=StaffRole.contractor, line_user_id=_WIN_STAFF)
        db.add(staff)
        await db.commit()

        return client.id, project.id, crew.id, staff.id


# ---------------------------------------------------------------------------
# (a) report BEFORE date_start → not-started message, NO CrewReport created
# ---------------------------------------------------------------------------
async def test_report_before_date_start_blocked(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    import app.services.crew_handler as ch

    async def _fake_store(mid):
        return "https://placehold.co/test"

    monkeypatch.setattr(ch, "_store_line_image", _fake_store)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="WIN Crew",
                category="水電",
                date_start=_TODAY + timedelta(days=3),
                date_end=_TODAY + timedelta(days=10),
                status="scheduled",
            )
            db.add(assignment)
            await db.commit()

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            msgs = await handle_crew_image(db, crew, "fake_msg_before", "")

        assert len(msgs) == 1
        text = msgs[0]["text"]
        assert "還沒開工" in text or "進場" in text, f"expected not-started message, got: {text}"

        async with AsyncSessionLocal() as db:
            count = (await db.execute(select(CrewReport).where(CrewReport.crew_id == crew_id))).scalars().all()
            assert len(count) == 0, f"no report should be created before date_start, got {len(count)}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (b) report AFTER date_end but status in_progress (over-run) → STILL allowed
# ---------------------------------------------------------------------------
async def test_report_overrun_still_allowed(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    import app.services.crew_handler as ch

    async def _fake_store(mid):
        return "https://placehold.co/test"

    monkeypatch.setattr(ch, "_store_line_image", _fake_store)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="WIN Crew",
                category="水電",
                date_start=_TODAY - timedelta(days=10),
                date_end=_TODAY - timedelta(days=2),
                status="in_progress",
                actual_days=5,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            msgs = await handle_crew_image(db, crew, "fake_msg_overrun", "")

        assert len(msgs) == 2, f"expected 2 messages (report + ETC ask), got: {msgs}"
        assert "驗證" in msgs[0]["text"], f"expected confirmation, got: {msgs[0]}"
        assert "還要" in msgs[1]["text"], f"expected ETC ask, got: {msgs[1]}"

        async with AsyncSessionLocal() as db:
            reports = (await db.execute(select(CrewReport).where(CrewReport.crew_id == crew_id))).scalars().all()
            assert len(reports) == 1, f"expected 1 report created for over-run, got {len(reports)}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (c) report when assignment is DONE → 已結案 message, NO report created
# ---------------------------------------------------------------------------
async def test_report_done_assignment_blocked(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    import app.services.crew_handler as ch

    async def _fake_store(mid):
        return "https://placehold.co/test"

    monkeypatch.setattr(ch, "_store_line_image", _fake_store)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="WIN Crew",
                category="水電",
                date_start=_TODAY - timedelta(days=5),
                date_end=_TODAY + timedelta(days=2),
                status="done",
                actual_days=5,
            )
            db.add(assignment)
            await db.commit()

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            msgs = await handle_crew_image(db, crew, "fake_msg_done", "")

        assert len(msgs) == 1
        text = msgs[0]["text"]
        assert "已結案" in text, f"expected 已結案 message, got: {text}"

        async with AsyncSessionLocal() as db:
            reports = (await db.execute(select(CrewReport).where(CrewReport.crew_id == crew_id))).scalars().all()
            assert len(reports) == 0, f"no report should be created for done assignment, got {len(reports)}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (d) pick_project to a not-started assignment → refused; to a done → refused
# ---------------------------------------------------------------------------
async def test_pick_project_not_started_refused(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="WIN Crew",
                category="木作",
                date_start=_TODAY + timedelta(days=5),
                date_end=_TODAY + timedelta(days=15),
                status="scheduled",
            )
            db.add(assignment)
            # manually insert a report in awaiting_project state
            crew_row = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            report = CrewReport(
                crew_id=crew_row.id,
                photos=["https://placehold.co/test"],
                line_message_ids=["fake_pick_msg"],
                status=CrewReportStatus.awaiting_project,
            )
            db.add(report)
            await db.commit()
            report_id = report.id

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            msgs = await handle_pick_project(db, crew, str(report_id), str(project_id))

        assert len(msgs) == 1
        text = msgs[0]["text"]
        assert "還沒開工" in text or "進場" in text, f"expected not-started refusal, got: {text}"

        async with AsyncSessionLocal() as db:
            rpt = await db.get(CrewReport, report_id)
            assert rpt.project_id is None, f"report project_id should not be set on refusal, got: {rpt.project_id}"
    finally:
        await _cleanup()


async def test_pick_project_done_refused(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="WIN Crew",
                category="油漆",
                date_start=_TODAY - timedelta(days=5),
                date_end=_TODAY - timedelta(days=1),
                status="done",
                actual_days=4,
            )
            db.add(assignment)
            crew_row = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            report = CrewReport(
                crew_id=crew_row.id,
                photos=["https://placehold.co/test"],
                line_message_ids=["fake_pick_done_msg"],
                status=CrewReportStatus.awaiting_project,
            )
            db.add(report)
            await db.commit()
            report_id = report.id

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            msgs = await handle_pick_project(db, crew, str(report_id), str(project_id))

        assert len(msgs) == 1
        text = msgs[0]["text"]
        assert "已結案" in text, f"expected 已結案 refusal, got: {text}"

        async with AsyncSessionLocal() as db:
            rpt = await db.get(CrewReport, report_id)
            assert rpt.project_id is None, f"report project_id should not be set on done refusal, got: {rpt.project_id}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (e) ETC answer on a DONE assignment → remaining_days NOT written + 已結案
# ---------------------------------------------------------------------------
async def test_etc_on_done_assignment_blocked(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="WIN Crew",
                date_start=_TODAY - timedelta(days=3),
                date_end=_TODAY - timedelta(days=1),
                status="done",
                actual_days=2,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            await set_pending(db, _WIN_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            msgs = await handle_crew_text(db, crew, "3")

        assert any("已結案" in m.get("text", "") for m in msgs), f"expected 已結案 reply, got: {msgs}"

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days is None, f"remaining_days must NOT be written for done assignment, got: {a.remaining_days}"

        async with AsyncSessionLocal() as db:
            ref = await pop_pending(db, _WIN_CREW, "crew_etc")
            assert ref is None, f"pending should be cleared after ETC on done, got: {ref}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (f) normal in-window report → report created + ETC ask
# ---------------------------------------------------------------------------
async def test_normal_in_window_report_works(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    import app.services.crew_handler as ch

    async def _fake_store(mid):
        return "https://placehold.co/test"

    monkeypatch.setattr(ch, "_store_line_image", _fake_store)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="WIN Crew",
                date_start=_TODAY - timedelta(days=1),
                date_end=_TODAY + timedelta(days=5),
                status="in_progress",
                actual_days=1,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _WIN_CREW))).scalar_one()
            msgs = await handle_crew_image(db, crew, "fake_msg_inwindow", "")

        assert len(msgs) == 2, f"expected 2 messages, got: {msgs}"
        assert "驗證" in msgs[0]["text"], f"expected confirmation, got: {msgs[0]}"
        assert "還要" in msgs[1]["text"], f"expected ETC ask, got: {msgs[1]}"

        async with AsyncSessionLocal() as db:
            reports = (await db.execute(select(CrewReport).where(CrewReport.crew_id == crew_id))).scalars().all()
            assert len(reports) == 1, f"expected 1 report for in-window, got {len(reports)}"

        async with AsyncSessionLocal() as db:
            row = (await db.execute(
                select(PendingComm).where(
                    PendingComm.line_user_id == _WIN_CREW,
                    PendingComm.kind == "crew_etc",
                )
            )).scalar_one_or_none()
            assert row is not None, "PendingComm not set after in-window report"
            assert row.ref_id == str(assignment_id)
    finally:
        await _cleanup()
