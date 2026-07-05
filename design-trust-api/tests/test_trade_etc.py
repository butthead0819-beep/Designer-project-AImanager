"""ETC (remaining-days) flow: ask-after-report, numeric parse, trade_pct formula, regression.

All DB tests use unique line IDs prefixed U_etc_ to avoid clashing with other modules.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import Crew
from app.models.crew_report import CrewReport
from app.models.pending_comms import PendingComm
from app.models.project import CrewAssignment, Milestone, Project
from app.models.staff import StaffMember, StaffRole
from app.repositories.pending_comms import pop_pending, set_pending
from app.services import line_push, llm_client
from app.services.crew_handler import handle_crew_image, handle_crew_text
from app.services.dashboard import trade_pct

_ETC_CLIENT = "U_etc_client_001"
_ETC_CREW   = "U_etc_crew_001"
_ETC_STAFF  = "U_etc_staff_001"

_TODAY   = date.today()
_D_START = _TODAY - timedelta(days=5)
_D_END   = _TODAY + timedelta(days=10)


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PendingComm).where(PendingComm.line_user_id == _ETC_CREW))

        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one_or_none()
        if crew:
            await db.execute(delete(CrewReport).where(CrewReport.crew_id == crew.id))

        client = (await db.execute(select(Client).where(Client.line_user_id == _ETC_CLIENT))).scalar_one_or_none()
        if client:
            projects = (await db.execute(select(Project).where(Project.client_id == client.id))).scalars().all()
            for proj in projects:
                await db.execute(delete(Milestone).where(Milestone.project_id == proj.id))
            await db.execute(delete(Project).where(Project.client_id == client.id))
            await db.execute(delete(Client).where(Client.id == client.id))

        if crew:
            await db.execute(delete(Crew).where(Crew.id == crew.id))

        staff = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _ETC_STAFF))).scalar_one_or_none()
        if staff:
            await db.execute(delete(StaffMember).where(StaffMember.id == staff.id))

        await db.commit()


async def _seed_base():
    """Insert client, project, crew, staff; return their IDs."""
    async with AsyncSessionLocal() as db:
        client = Client(name="ETC Client", line_user_id=_ETC_CLIENT)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="ETC Project")
        db.add(project)
        await db.flush()

        crew = Crew(name="ETC Crew", line_user_id=_ETC_CREW)
        db.add(crew)
        await db.flush()

        staff = StaffMember(name="ETC Staff", role=StaffRole.contractor, line_user_id=_ETC_STAFF)
        db.add(staff)
        await db.commit()

        return client.id, project.id, crew.id, staff.id


# ---------------------------------------------------------------------------
# (a) ask happens after handle_crew_image single path
# ---------------------------------------------------------------------------
async def test_ask_after_crew_image_single_path(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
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
                crew_name="ETC Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=1,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one()
            msgs = await handle_crew_image(db, crew, "fake_msg_id", "")

        assert len(msgs) == 2, f"expected 2 messages, got {msgs}"
        assert "驗證" in msgs[0]["text"], f"msgs[0] missing '驗證': {msgs[0]}"
        assert "還要" in msgs[1]["text"], f"msgs[1] missing '還要': {msgs[1]}"

        async with AsyncSessionLocal() as db:
            row = (await db.execute(
                select(PendingComm).where(
                    PendingComm.line_user_id == _ETC_CREW,
                    PendingComm.kind == "crew_etc",
                )
            )).scalar_one_or_none()
            assert row is not None, "PendingComm not found after image report"
            assert row.ref_id == str(assignment_id), f"ref_id mismatch: {row.ref_id!r} != {str(assignment_id)!r}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (b) numeric reply '2' writes remaining_days and clears pending
# ---------------------------------------------------------------------------
async def test_numeric_reply_writes_remaining_days(monkeypatch):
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
                crew_name="ETC Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=3,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            await set_pending(db, _ETC_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one()
            msgs = await handle_crew_text(db, crew, "2")

        assert any("2" in m.get("text", "") for m in msgs), f"confirm msg missing '2': {msgs}"

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days == 2, f"expected remaining_days=2, got {a.remaining_days}"

        async with AsyncSessionLocal() as db:
            ref = await pop_pending(db, _ETC_CREW, "crew_etc")
            assert ref is None, f"pending should be cleared, got: {ref}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (c) '還要2天' parses to remaining_days=2
# ---------------------------------------------------------------------------
async def test_chinese_form_parses_correctly(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    async def _mock_parse(text):
        # Regex: extract single number from common Chinese ETC phrases
        import re
        m = re.search(r"(\d{1,2})", text)
        return int(m.group(1)) if m else None

    monkeypatch.setattr(line_push, "push_messages", _noop)
    monkeypatch.setattr(llm_client, "parse_remaining_days", _mock_parse)

    try:
        _, project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            assignment = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="ETC Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=3,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            await set_pending(db, _ETC_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one()
            await handle_crew_text(db, crew, "還要2天")

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days == 2, f"'還要2天' should parse to 2, got {a.remaining_days}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (d) '0' -> remaining_days=0, trade_pct==99 (status not done)
# ---------------------------------------------------------------------------
async def test_zero_remaining_gives_pct_99(monkeypatch):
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
                crew_name="ETC Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=3,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            await set_pending(db, _ETC_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one()
            msgs = await handle_crew_text(db, crew, "0")

        assert any("完成" in m.get("text", "") for m in msgs), f"today-completable msg missing: {msgs}"

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days == 0, f"expected remaining_days=0, got {a.remaining_days}"
            assert a.status != "done", "status must NOT be 'done' until contractor approve_complete"
            assert trade_pct(a) == 99, f"expected 99, got {trade_pct(a)}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (e) non-numeric cancels pending silently; 今天去哪 still returns schedule
# ---------------------------------------------------------------------------
async def test_non_numeric_cancels_pending_and_crew_text_works(monkeypatch):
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
                crew_name="ETC Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=2,
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        async with AsyncSessionLocal() as db:
            await set_pending(db, _ETC_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one()
            msgs = await handle_crew_text(db, crew, "今天去哪個案場")

        # Pending silently cancelled → falls through to 派工 schedule answer
        texts = [m.get("text", "") for m in msgs]
        assert any("ETC Project" in t or "派工" in t or _TODAY.isoformat() in t for t in texts), \
            f"expected 派工 answer, got: {msgs}"

        # Pending is gone (was already popped inside handle_crew_text)
        async with AsyncSessionLocal() as db:
            ref = await pop_pending(db, _ETC_CREW, "crew_etc")
            assert ref is None, f"pending should be cleared after non-numeric, got: {ref}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (f) trade_pct pure-unit: ETC formula and day-based fallback
# ---------------------------------------------------------------------------
class _A:
    """Minimal CrewAssignment stand-in."""
    def __init__(self, status, actual_days, date_start, date_end, remaining_days=None):
        self.status = status
        self.actual_days = actual_days
        self.date_start = date_start
        self.date_end = date_end
        self.remaining_days = remaining_days


def test_trade_pct_etc_formula():
    a = _A("in_progress", 3, date(2024, 1, 1), date(2024, 1, 20), remaining_days=2)
    assert trade_pct(a) == 60, f"3/(3+2)*100=60, got {trade_pct(a)}"


def test_trade_pct_etc_fallback_when_remaining_none():
    a = _A("in_progress", 3, date(2024, 1, 1), date(2024, 1, 10), remaining_days=None)
    # day-based: 10 planned, 3 actual -> 30
    assert trade_pct(a) == 30, f"day-based fallback 3/10*100=30, got {trade_pct(a)}"


def test_trade_pct_done_ignores_etc():
    a = _A("done", 5, date(2024, 1, 1), date(2024, 1, 10), remaining_days=2)
    assert trade_pct(a) == 100, f"done -> 100 regardless of remaining_days, got {trade_pct(a)}"


# ---------------------------------------------------------------------------
# (g) regression: next-day report re-asks; worse estimate lowers pct (3+3->50)
# ---------------------------------------------------------------------------
async def test_regression_worse_estimate_lowers_pct(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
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
                crew_name="ETC Crew",
                date_start=_D_START,
                date_end=_D_END,
                status="in_progress",
                actual_days=3,
                remaining_days=1,  # previous optimistic estimate
            )
            db.add(assignment)
            await db.commit()
            assignment_id = assignment.id

        # Next-day report: re-ask fires; pending overwrites previous
        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one()
            msgs = await handle_crew_image(db, crew, "fake_msg_id_2", "")

        assert len(msgs) == 2, f"re-ask expected after second report, got {msgs}"
        assert "還要" in msgs[1]["text"], f"ETC question missing in msgs[1]: {msgs[1]}"

        async with AsyncSessionLocal() as db:
            row = (await db.execute(
                select(PendingComm).where(
                    PendingComm.line_user_id == _ETC_CREW,
                    PendingComm.kind == "crew_etc",
                )
            )).scalar_one_or_none()
            assert row is not None, "pending not re-set after second report"

        # Crew gives worse estimate: 3 more days
        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _ETC_CREW))).scalar_one()
            await handle_crew_text(db, crew, "3")

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days == 3, f"expected remaining_days=3, got {a.remaining_days}"
            # actual=3, remaining=3 -> 3/6*100 = 50
            assert trade_pct(a) == 50, f"expected 50 (worse estimate), got {trade_pct(a)}"
    finally:
        await _cleanup()
