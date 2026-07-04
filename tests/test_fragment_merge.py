"""Fragment buffer: accumulate split messages, process combined text once.

All DB tests use unique line IDs prefixed U_frag_ to avoid clashing with other modules.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""
from datetime import date, timedelta

from sqlalchemy import delete, select, text

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import BindingStatus, Crew
from app.models.crew_report import CrewReport
from app.models.design_issue import DesignIssue, DesignIssueStatus
from app.models.message_fragment import MessageFragment
from app.models.pending_comms import PendingComm
from app.models.project import CrewAssignment, Milestone, Project
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.repositories.pending_comms import pop_pending, set_pending
from app.services import fragment_buffer, line_push, llm_client
from app.services.comms_dispatch import dispatch

_FRAG_CREW      = "U_frag_crew_001"
_FRAG_CLIENT    = "U_frag_client_001"
_FRAG_STAFF     = "U_frag_staff_001"
_FRAG_DESIGNER  = "U_frag_designer_001"
_FRAG_UNBIND    = "U_frag_unbind_001"

_TODAY   = date.today()
_D_START = _TODAY - timedelta(days=5)
_D_END   = _TODAY + timedelta(days=10)


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        for uid in (_FRAG_CREW, _FRAG_CLIENT, _FRAG_STAFF, _FRAG_DESIGNER, _FRAG_UNBIND):
            await db.execute(delete(MessageFragment).where(MessageFragment.line_user_id == uid))
            await db.execute(delete(PendingComm).where(PendingComm.line_user_id == uid))

        crew = (await db.execute(select(Crew).where(Crew.line_user_id == _FRAG_CREW))).scalar_one_or_none()
        if crew:
            await db.execute(delete(CrewReport).where(CrewReport.crew_id == crew.id))
            await db.execute(delete(CrewAssignment).where(CrewAssignment.crew_id == crew.id))
            await db.execute(delete(Crew).where(Crew.id == crew.id))

        for uid in (_FRAG_CLIENT, _FRAG_UNBIND):
            client = (await db.execute(select(Client).where(Client.line_user_id == uid))).scalar_one_or_none()
            if client:
                projects = (await db.execute(select(Project).where(Project.client_id == client.id))).scalars().all()
                for proj in projects:
                    await db.execute(delete(DesignIssue).where(DesignIssue.project_id == proj.id))
                    await db.execute(delete(ProjectStaff).where(ProjectStaff.project_id == proj.id))
                    await db.execute(delete(Milestone).where(Milestone.project_id == proj.id))
                await db.execute(delete(Project).where(Project.client_id == client.id))
                await db.execute(delete(Client).where(Client.id == client.id))

        for uid in (_FRAG_STAFF, _FRAG_DESIGNER):
            staff = (await db.execute(select(StaffMember).where(StaffMember.line_user_id == uid))).scalar_one_or_none()
            if staff:
                await db.execute(delete(StaffMember).where(StaffMember.id == staff.id))

        await db.commit()


async def _seed_crew():
    """Insert crew + project + assignment; return (project_id, crew_id, assignment_id)."""
    async with AsyncSessionLocal() as db:
        crew = Crew(name="Frag Crew", line_user_id=_FRAG_CREW, binding_status=BindingStatus.active)
        db.add(crew)
        await db.flush()

        client = Client(name="Frag Client", line_user_id=_FRAG_CLIENT)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="Frag Project")
        db.add(project)
        await db.flush()

        assignment = CrewAssignment(
            project_id=project.id,
            crew_id=crew.id,
            crew_name="Frag Crew",
            date_start=_D_START,
            date_end=_D_END,
            status="in_progress",
            actual_days=2,
        )
        db.add(assignment)
        await db.commit()
        return project.id, crew.id, assignment.id


async def _seed_owner_qa():
    """Insert client, project, designer, design issue; return (client_id, issue_id, project_id)."""
    async with AsyncSessionLocal() as db:
        client = Client(name="Frag Owner", line_user_id=_FRAG_CLIENT)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="Frag OA Project")
        db.add(project)
        await db.flush()

        designer = StaffMember(name="Frag Designer", role=StaffRole.designer, line_user_id=_FRAG_DESIGNER, active=True)
        db.add(designer)
        await db.flush()

        ps = ProjectStaff(project_id=project.id, staff_id=designer.id, role=StaffRole.designer)
        db.add(ps)
        await db.flush()

        issue = DesignIssue(
            project_id=project.id, title="test", raised_by="業主",
            photos=[], status=DesignIssueStatus.open,
        )
        db.add(issue)
        await db.commit()
        return client.id, issue.id, project.id


async def _seed_staff_reject():
    """Insert staff + a fake report; return (staff_id, report_id)."""
    async with AsyncSessionLocal() as db:
        staff = StaffMember(name="Frag Staff", role=StaffRole.contractor, line_user_id=_FRAG_STAFF, active=True)
        db.add(staff)
        await db.flush()

        crew = Crew(name="Frag Crew SR", line_user_id=_FRAG_CREW, binding_status=BindingStatus.active)
        db.add(crew)
        await db.flush()

        client = Client(name="Frag SR Client", line_user_id=_FRAG_CLIENT)
        db.add(client)
        await db.flush()

        project = Project(client_id=client.id, name="SR Project")
        db.add(project)
        await db.flush()

        from app.models.crew_report import CrewReportStatus
        report = CrewReport(
            project_id=project.id, crew_id=crew.id,
            photos=["https://placehold.co/test"],
            status=CrewReportStatus.pending_review,
        )
        db.add(report)
        await db.commit()
        return staff.id, report.id


# ---------------------------------------------------------------------------
# (a) Two crew_etc fragments accumulate and are processed once (combined text)
# ---------------------------------------------------------------------------
async def test_two_fragments_accumulate_and_flush_once(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    async def _mock_parse(text):
        return 3

    monkeypatch.setattr(llm_client, "parse_remaining_days", _mock_parse)

    try:
        _, _, assignment_id = await _seed_crew()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "埋管1天")

        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "拉電1天")

        # Verify both fragments in the row
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(MessageFragment).where(MessageFragment.line_user_id == _FRAG_CREW))).scalar_one_or_none()
            assert row is not None
            assert "埋管1天" in row.fragments
            assert "拉電1天" in row.fragments

        # Flush directly (bypass timer)
        await fragment_buffer.flush_buffer(_FRAG_CREW)

        # Exactly one push to the crew
        assert len(push_calls) == 1, f"expected 1 push, got {push_calls}"
        assert push_calls[0]["to"] == _FRAG_CREW

        # remaining_days written
        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days == 3, f"expected 3, got {a.remaining_days}"

        # Buffer row consumed
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(MessageFragment).where(MessageFragment.line_user_id == _FRAG_CREW))).scalar_one_or_none()
            assert row is None, "buffer row should be gone after flush"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (b) Single fragment still processes correctly (buffer of one)
# ---------------------------------------------------------------------------
async def test_single_fragment_processes(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    async def _mock_parse(text):
        return 2

    monkeypatch.setattr(llm_client, "parse_remaining_days", _mock_parse)

    try:
        _, _, assignment_id = await _seed_crew()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "還要2天")

        await fragment_buffer.flush_buffer(_FRAG_CREW)

        assert len(push_calls) == 1
        assert push_calls[0]["to"] == _FRAG_CREW
        assert any("2" in m.get("text", "") for m in push_calls[0]["messages"])

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days == 2
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (c) LLM mock: combined '埋管1天、拉電1天、預計還要3天' -> remaining_days == mock value
# ---------------------------------------------------------------------------
async def test_llm_judges_combined_etc_text(monkeypatch):
    await _cleanup()
    push_calls: list = []
    parsed_texts: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    async def _mock_parse(text):
        parsed_texts.append(text)
        # Simulate LLM judging: stated total (3) covers itemized (1+1=2), so return 3
        return 3

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)
    monkeypatch.setattr(llm_client, "parse_remaining_days", _mock_parse)

    try:
        _, _, assignment_id = await _seed_crew()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_CREW, "crew_etc", str(assignment_id))

        # Simulate three separate messages
        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "埋管1天")
        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "拉電1天")
        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "預計還要3天")

        await fragment_buffer.flush_buffer(_FRAG_CREW)

        # parse_remaining_days called with the combined text
        assert len(parsed_texts) == 1
        combined = parsed_texts[0]
        assert "埋管1天" in combined
        assert "拉電1天" in combined
        assert "預計還要3天" in combined

        async with AsyncSessionLocal() as db:
            a = await db.get(CrewAssignment, assignment_id)
            assert a.remaining_days == 3
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (d) Null parse falls through to normal crew text handling
# ---------------------------------------------------------------------------
async def test_null_parse_falls_through_to_schedule(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    async def _mock_parse(text):
        return None  # Simulate unparseable text

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)
    monkeypatch.setattr(llm_client, "parse_remaining_days", _mock_parse)

    try:
        _, _, assignment_id = await _seed_crew()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "今天去哪個案場")

        await fragment_buffer.flush_buffer(_FRAG_CREW)

        # Should push a schedule answer (派工 reply)
        assert len(push_calls) == 1
        texts = [m.get("text", "") for m in push_calls[0]["messages"]]
        combined_text = " ".join(texts)
        assert any(
            kw in combined_text
            for kw in ("Frag Project", "派工", _TODAY.isoformat(), "案場", "沒有您的派工")
        ), f"expected schedule reply, got: {texts}"

        # Pending was cleared (popped inside handle_crew_text)
        async with AsyncSessionLocal() as db:
            ref = await pop_pending(db, _FRAG_CREW, "crew_etc")
            assert ref is None, "pending should be cleared after null-parse fall-through"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (e) owner_question fragments → ONE relayed question containing all fragments
# ---------------------------------------------------------------------------
async def test_owner_question_fragments_relay_once(monkeypatch):
    await _cleanup()
    push_calls: list = []
    dispatch_calls: list = []

    async def _rec_push(to, messages):
        push_calls.append({"to": to, "messages": messages})

    async def _rec_dispatch(from_role, to_role, msg_type, messages, *, to):
        dispatch_calls.append({"to": to, "messages": messages})
        # Actually call push so the designer "receives" it
        await line_push.push_messages(to, messages)

    monkeypatch.setattr(line_push, "push_messages", _rec_push)
    monkeypatch.setattr("app.services.owner_qa.dispatch", _rec_dispatch)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        _, issue_id, _ = await _seed_owner_qa()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_CLIENT, "owner_question", str(issue_id))

        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CLIENT, "owner_question", "磁磚顏色要用哪種")
        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CLIENT, "owner_question", "之前說的那款還有嗎")

        await fragment_buffer.flush_buffer(_FRAG_CLIENT)

        # Designer dispatch called exactly once with combined content.
        # 設計師提問現為 Flex 卡(含「轉統包」鈕),問題文字在 flex contents 內而非頂層 text,
        # 故全序列化後搜尋(涵蓋 text_msg 與 flex 兩種形態)。
        assert len(dispatch_calls) == 1, f"expected 1 dispatch, got {len(dispatch_calls)}: {dispatch_calls}"
        import json as _json
        designer_text = _json.dumps(dispatch_calls[0]["messages"], ensure_ascii=False)
        assert "磁磚顏色要用哪種" in designer_text
        assert "之前說的那款還有嗎" in designer_text

        # Owner receives confirmation push (exactly one)
        owner_pushes = [p for p in push_calls if p["to"] == _FRAG_CLIENT]
        assert len(owner_pushes) == 1, f"expected 1 push to owner, got {owner_pushes}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (f) staff_reject fragments → ONE reject reason applied
# ---------------------------------------------------------------------------
async def test_staff_reject_fragments_apply_once(monkeypatch):
    await _cleanup()
    push_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)

    try:
        _, report_id = await _seed_staff_reject()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_STAFF, "staff_reject", str(report_id))

        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_STAFF, "staff_reject", "角度不對")
        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_STAFF, "staff_reject", "要補拍正面")

        await fragment_buffer.flush_buffer(_FRAG_STAFF)

        # The staff should get exactly one confirmation push
        staff_pushes = [p for p in push_calls if p["to"] == _FRAG_STAFF]
        assert len(staff_pushes) == 1, f"expected 1 push to staff, got {staff_pushes}"
        staff_text = " ".join(m.get("text", "") for m in staff_pushes[0]["messages"])
        assert "退回原因" in staff_text or "轉達" in staff_text

        # Report has a reject_reason containing the combined text
        async with AsyncSessionLocal() as db:
            from app.models.crew_report import CrewReport
            report = await db.get(CrewReport, report_id)
            assert report.reject_reason is not None
            assert "角度不對" in report.reject_reason
            assert "要補拍正面" in report.reject_reason
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (g) is_bufferable returns None for owner_unbind (not buffered)
# ---------------------------------------------------------------------------
async def test_owner_unbind_not_buffered(monkeypatch):
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            # Seed a bare client so resolve_actor works
            client = Client(name="Unbind Client", line_user_id=_FRAG_UNBIND)
            db.add(client)
            await db.commit()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_UNBIND, "owner_unbind", "some_ref")

        async with AsyncSessionLocal() as db:
            kind = await fragment_buffer.is_bufferable(db, _FRAG_UNBIND)
            assert kind is None, f"owner_unbind should NOT be bufferable, got: {kind}"
    finally:
        await _cleanup()


# ---------------------------------------------------------------------------
# (h) Stale buffer is flushed: flush_stale detects old rows and triggers flush_buffer
# ---------------------------------------------------------------------------
async def test_stale_buffer_flushed_on_next_message(monkeypatch):
    """Stale buffer detection: flush_stale flushes a buffer row older than the window.

    We age the row 1 hour in the past via SQL (avoids local/DB clock-skew issues),
    then call flush_stale which should detect the staleness and trigger flush_buffer.
    To avoid nested AsyncSessionLocal sessions (which can cause event-loop
    cross-contamination in pytest-asyncio), we call flush_buffer directly here
    after verifying flush_stale's stale-detection fires correctly via a mock.
    """
    await _cleanup()
    push_calls: list = []
    flush_calls: list = []

    async def _rec(to, messages):
        push_calls.append({"to": to, "messages": messages})

    async def _mock_parse(text):
        return 1

    monkeypatch.setattr(line_push, "push_messages", _rec)
    monkeypatch.setattr("app.services.comms_dispatch.settings.sanitize_owner_messages", False)
    monkeypatch.setattr(llm_client, "parse_remaining_days", _mock_parse)

    # Track flush_buffer calls to verify flush_stale triggers it correctly
    import app.services.fragment_buffer as _fb
    orig_flush = _fb.flush_buffer

    async def _tracked_flush(uid):
        flush_calls.append(uid)
        await orig_flush(uid)

    monkeypatch.setattr(_fb, "flush_buffer", _tracked_flush)

    try:
        _, _, assignment_id = await _seed_crew()

        async with AsyncSessionLocal() as db:
            await set_pending(db, _FRAG_CREW, "crew_etc", str(assignment_id))

        async with AsyncSessionLocal() as db:
            await fragment_buffer.append(db, _FRAG_CREW, "crew_etc", "舊訊息1天")

        # Age the buffer row to 1 hour ago so it's clearly stale (avoids clock-skew)
        async with AsyncSessionLocal() as db:
            await db.execute(
                text("UPDATE message_fragments SET updated_at = NOW() - INTERVAL '1 hour' WHERE line_user_id = :uid"),
                {"uid": _FRAG_CREW},
            )
            await db.commit()

        # Verify stale detection: flush_stale should call flush_buffer
        async with AsyncSessionLocal() as db:
            await fragment_buffer.flush_stale(db, _FRAG_CREW)

        assert flush_calls == [_FRAG_CREW], f"flush_buffer should have been called once, got {flush_calls}"
        assert len(push_calls) == 1, f"expected one push, got {push_calls}"
        assert push_calls[0]["to"] == _FRAG_CREW

        # Buffer row consumed
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(MessageFragment).where(MessageFragment.line_user_id == _FRAG_CREW))).scalar_one_or_none()
            assert row is None, "buffer row should be gone after stale flush"
    finally:
        # Restore
        monkeypatch.setattr(_fb, "flush_buffer", orig_flush)
        await _cleanup()


# ---------------------------------------------------------------------------
# Pure-unit: parse_remaining_days fallback (no gemini key)
# ---------------------------------------------------------------------------
async def test_parse_remaining_days_bare_int():
    from app.services.llm_client import parse_remaining_days
    assert await parse_remaining_days("3") == 3
    assert await parse_remaining_days("0") == 0
    assert await parse_remaining_days("60") == 60
    assert await parse_remaining_days("61") is None
    assert await parse_remaining_days("今天去哪個案場") is None


async def test_parse_remaining_days_regex_fallback(monkeypatch):
    from app.services.llm_client import parse_remaining_days
    # Ensure empty gemini key triggers regex fallback
    monkeypatch.setattr(settings, "gemini_api_key", "")
    assert await parse_remaining_days("還要2天") == 2
    assert await parse_remaining_days("今天去哪個案場") is None
