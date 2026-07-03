"""ETC downstream-conflict check: when projected finish > next trade start, push schedule_conflict.

All DB tests use unique line IDs prefixed U_etc_conflict_ to avoid clashing with other modules.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import Crew
from app.models.pending_comms import PendingComm
from app.models.project import CrewAssignment, Project
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.repositories.pending_comms import set_pending
from app.services import line_push
from app.services.crew_handler import handle_crew_text

_CLIENT_LID = "U_etc_conflict_client_001"
_CREW_LID   = "U_etc_conflict_crew_001"
_CONT_LID   = "U_etc_conflict_cont_001"

_TODAY = date.today()


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        await db.execute(delete(PendingComm).where(PendingComm.line_user_id == _CREW_LID))

        client = (await db.execute(select(Client).where(Client.line_user_id == _CLIENT_LID))).scalar_one_or_none()
        if client:
            # ondelete=CASCADE on project_id FKs handles CrewAssignment and ProjectStaff rows
            await db.execute(delete(Project).where(Project.client_id == client.id))
            await db.execute(delete(Client).where(Client.id == client.id))

        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LID))).scalar_one_or_none()
        if crew:
            await db.execute(delete(Crew).where(Crew.id == crew.id))

        contractor = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == _CONT_LID))).scalar_one_or_none()
        if contractor:
            await db.execute(delete(StaffMember).where(StaffMember.id == contractor.id))

        await db.commit()


async def _seed_base():
    """Seed client, project, crew, contractor; return (project_id, crew_id, contractor_id)."""
    async with AsyncSessionLocal() as db:
        client = Client(name="Conflict Client", line_user_id=_CLIENT_LID)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="Conflict Project")
        db.add(project)
        await db.flush()

        crew = Crew(name="水電班", line_user_id=_CREW_LID)
        db.add(crew)
        await db.flush()

        contractor = StaffMember(
            name="Conflict Contractor",
            role=StaffRole.contractor,
            line_user_id=_CONT_LID,
            active=True,
        )
        db.add(contractor)
        await db.commit()

        return project.id, crew.id, contractor.id


# ---------------------------------------------------------------------------
# (a) conflict detected: push to bound project contractor with numbers in text
# ---------------------------------------------------------------------------
async def test_conflict_detected_pushes_to_bound_contractor(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        project_id, crew_id, contractor_id = await _seed_base()

        async with AsyncSessionLocal() as db:
            current = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="水電班",
                category="水電",
                date_start=_TODAY - timedelta(days=3),
                date_end=_TODAY + timedelta(days=10),
                status="in_progress",
                actual_days=3,
            )
            db.add(current)
            await db.flush()
            current_id = current.id

            # Next trade starts in 2 days; remaining=3 → projected=today+3 > today+2 → conflict
            nxt = CrewAssignment(
                project_id=project_id,
                crew_name="泥作班",
                category="泥作",
                date_start=_TODAY + timedelta(days=2),
                date_end=_TODAY + timedelta(days=8),
                status="scheduled",
            )
            db.add(nxt)
            await db.flush()

            ps = ProjectStaff(project_id=project_id, staff_id=contractor_id, role=StaffRole.contractor)
            db.add(ps)
            await db.commit()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _CREW_LID, "crew_etc", str(current_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LID))).scalar_one()
            msgs = await handle_crew_text(db, crew, "3")

        # crew reply is unchanged
        assert any("3" in m.get("text", "") for m in msgs), f"crew reply missing '3': {msgs}"

        # conflict push goes to bound contractor
        conflict_calls = [c for c in push_calls if c["to"] == _CONT_LID]
        assert conflict_calls, f"no conflict push to contractor; all calls: {push_calls}"

        pushed_text = conflict_calls[0]["messages"][0]["text"]
        assert "水電" in pushed_text, f"current trade missing: {pushed_text}"
        assert "3 天" in pushed_text, f"remaining_days '3 天' missing: {pushed_text}"
        assert "泥作" in pushed_text, f"next trade missing: {pushed_text}"

        finish_mmdd = (_TODAY + timedelta(days=3)).strftime("%m/%d")
        assert finish_mmdd in pushed_text, f"projected finish {finish_mmdd!r} missing: {pushed_text}"

        start_mmdd = (_TODAY + timedelta(days=2)).strftime("%m/%d")
        assert start_mmdd in pushed_text, f"next start {start_mmdd!r} missing: {pushed_text}"

        assert "2 天後" in pushed_text, f"gap '2 天後' missing: {pushed_text}"

    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (b) no push when remaining fits before next trade
# ---------------------------------------------------------------------------
async def test_no_push_when_remaining_fits(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        project_id, crew_id, contractor_id = await _seed_base()

        async with AsyncSessionLocal() as db:
            current = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="水電班",
                category="水電",
                date_start=_TODAY - timedelta(days=3),
                date_end=_TODAY + timedelta(days=10),
                status="in_progress",
                actual_days=3,
            )
            db.add(current)
            await db.flush()
            current_id = current.id

            # Next trade starts in 5 days; remaining=2 → projected=today+2 ≤ today+5 → no conflict
            nxt = CrewAssignment(
                project_id=project_id,
                crew_name="泥作班",
                category="泥作",
                date_start=_TODAY + timedelta(days=5),
                date_end=_TODAY + timedelta(days=10),
                status="scheduled",
            )
            db.add(nxt)
            await db.flush()

            ps = ProjectStaff(project_id=project_id, staff_id=contractor_id, role=StaffRole.contractor)
            db.add(ps)
            await db.commit()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _CREW_LID, "crew_etc", str(current_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LID))).scalar_one()
            await handle_crew_text(db, crew, "2")

        conflict_calls = [c for c in push_calls if c["to"] == _CONT_LID]
        assert not conflict_calls, f"unexpected conflict push when remaining fits: {conflict_calls}"

    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (c) no push when there is no next assignment
# ---------------------------------------------------------------------------
async def test_no_push_when_no_next_assignment(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        project_id, crew_id, contractor_id = await _seed_base()

        async with AsyncSessionLocal() as db:
            current = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="水電班",
                category="水電",
                date_start=_TODAY - timedelta(days=3),
                date_end=_TODAY + timedelta(days=10),
                status="in_progress",
                actual_days=3,
            )
            db.add(current)
            await db.flush()
            current_id = current.id

            ps = ProjectStaff(project_id=project_id, staff_id=contractor_id, role=StaffRole.contractor)
            db.add(ps)
            await db.commit()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _CREW_LID, "crew_etc", str(current_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LID))).scalar_one()
            msgs = await handle_crew_text(db, crew, "5")

        assert any("5" in m.get("text", "") for m in msgs), f"crew reply missing '5': {msgs}"
        conflict_calls = [c for c in push_calls if c["to"] == _CONT_LID]
        assert not conflict_calls, f"unexpected conflict push when no next assignment: {conflict_calls}"

    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (d) no push when remaining_days == 0
# ---------------------------------------------------------------------------
async def test_no_push_when_remaining_zero(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        project_id, crew_id, contractor_id = await _seed_base()

        async with AsyncSessionLocal() as db:
            current = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="水電班",
                category="水電",
                date_start=_TODAY - timedelta(days=3),
                date_end=_TODAY + timedelta(days=5),
                status="in_progress",
                actual_days=3,
            )
            db.add(current)
            await db.flush()
            current_id = current.id

            # Next trade would collide if remaining>0, but remaining=0 so helper self-skips
            nxt = CrewAssignment(
                project_id=project_id,
                crew_name="泥作班",
                category="泥作",
                date_start=_TODAY + timedelta(days=1),
                date_end=_TODAY + timedelta(days=5),
                status="scheduled",
            )
            db.add(nxt)
            await db.flush()

            ps = ProjectStaff(project_id=project_id, staff_id=contractor_id, role=StaffRole.contractor)
            db.add(ps)
            await db.commit()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _CREW_LID, "crew_etc", str(current_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LID))).scalar_one()
            msgs = await handle_crew_text(db, crew, "0")

        assert any("完成" in m.get("text", "") for m in msgs), f"crew reply missing '完成': {msgs}"
        conflict_calls = [c for c in push_calls if c["to"] == _CONT_LID]
        assert not conflict_calls, f"unexpected conflict push when remaining=0: {conflict_calls}"

    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (e) fallback to all bound contractors when no ProjectStaff for the project
# ---------------------------------------------------------------------------
async def test_fallback_to_all_bound_contractors(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        project_id, crew_id, _ = await _seed_base()
        # Deliberately NO ProjectStaff row for this project — contractor is still in DB

        async with AsyncSessionLocal() as db:
            current = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="水電班",
                category="水電",
                date_start=_TODAY - timedelta(days=3),
                date_end=_TODAY + timedelta(days=10),
                status="in_progress",
                actual_days=3,
            )
            db.add(current)
            await db.flush()
            current_id = current.id

            nxt = CrewAssignment(
                project_id=project_id,
                crew_name="泥作班",
                category="泥作",
                date_start=_TODAY + timedelta(days=2),
                date_end=_TODAY + timedelta(days=8),
                status="scheduled",
            )
            db.add(nxt)
            await db.commit()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _CREW_LID, "crew_etc", str(current_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LID))).scalar_one()
            await handle_crew_text(db, crew, "3")

        # Fallback: push must reach the all-bound contractor even without ProjectStaff
        conflict_calls = [c for c in push_calls if c["to"] == _CONT_LID]
        assert conflict_calls, f"expected fallback push to contractor; all calls: {push_calls}"
        pushed_text = conflict_calls[0]["messages"][0]["text"]
        assert "排程" in pushed_text, f"conflict message missing '排程': {pushed_text}"

    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (f) computation error does not break the crew reply
# ---------------------------------------------------------------------------
async def test_computation_error_does_not_break_reply(monkeypatch):
    await _cleanup()

    async def _noop(to, messages):
        pass

    monkeypatch.setattr(line_push, "push_messages", _noop)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    import app.services.crew_handler as ch

    async def _boom(*args, **kwargs):
        raise RuntimeError("simulated conflict check failure")

    monkeypatch.setattr(ch, "_warn_downstream_conflict", _boom)

    try:
        project_id, crew_id, _ = await _seed_base()

        async with AsyncSessionLocal() as db:
            current = CrewAssignment(
                project_id=project_id,
                crew_id=crew_id,
                crew_name="水電班",
                category="水電",
                date_start=_TODAY - timedelta(days=3),
                date_end=_TODAY + timedelta(days=10),
                status="in_progress",
                actual_days=3,
            )
            db.add(current)
            await db.commit()
            current_id = current.id

        async with AsyncSessionLocal() as db:
            await set_pending(db, _CREW_LID, "crew_etc", str(current_id))

        async with AsyncSessionLocal() as db:
            crew = (await db.execute(select(Crew).where(Crew.line_user_id == _CREW_LID))).scalar_one()
            msgs = await handle_crew_text(db, crew, "3")

        assert msgs, "crew reply must be returned even when conflict check raises"
        assert any("3" in m.get("text", "") for m in msgs), f"crew reply missing '3': {msgs}"

        # remaining_days must be persisted despite the error
        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, current_id)
            assert a is not None and a.remaining_days == 3, f"remaining_days not persisted: {a}"

    finally:
        await _cleanup()
