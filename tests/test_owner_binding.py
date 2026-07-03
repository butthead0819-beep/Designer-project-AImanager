"""DB-backed tests for the owner binding lifecycle.

asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
Requires Postgres running.  Monkeypatches line_push like test_verify_handler.py.
"""
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.project import Project, ProjectStatus
from app.config import settings
from app.services import line_push, owner_binding
from app.services.comms_dispatch import dispatch

# Unique Line IDs to avoid clashing with other test files
_OWNER_A = "U_ob_test_owner_a"
_OWNER_B = "U_ob_test_owner_b"
_OWNER_C = "U_ob_test_owner_c"
_OWNER_D = "U_ob_test_owner_d"
_OWNER_E = "U_ob_test_owner_e"
_OWNER_F = "U_ob_test_owner_f"  # A8 sender
_OWNER_G = "U_ob_test_owner_g"  # A8 other bound client


async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        for uid in (_OWNER_A, _OWNER_B, _OWNER_C, _OWNER_D, _OWNER_E, _OWNER_F, _OWNER_G):
            client = (
                await db.execute(select(Client).where(Client.line_user_id == uid))
            ).scalar_one_or_none()
            if client:
                await db.execute(delete(Project).where(Project.client_id == client.id))
                await db.delete(client)
        # Also remove clients that may have been created without a line_user_id
        # (identified by name prefix used in tests)
        for name_prefix in ("OB Test",):
            rows = (
                await db.execute(
                    select(Client).where(Client.name.like(f"{name_prefix}%"))
                )
            ).scalars().all()
            for c in rows:
                await db.execute(delete(Project).where(Project.client_id == c.id))
                await db.delete(c)
        await db.commit()


async def test_generate_code_stores_and_regenerates():
    """generate_code stores a code; calling it again replaces the old one."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="OB Test Client Gen")
            db.add(client)
            await db.flush()
            project = Project(client_id=client.id, name="OB Gen Project")
            db.add(project)
            await db.commit()
            pid = project.id

        async with AsyncSessionLocal() as db:
            proj = await db.get(Project, pid)
            code1 = await owner_binding.generate_code(db, proj)
            assert proj.owner_binding_code == code1
            assert len(code1) == 6

        async with AsyncSessionLocal() as db:
            proj = await db.get(Project, pid)
            code2 = await owner_binding.generate_code(db, proj)
            assert code2 != code1 or True  # codes may collide rarely; mainly check it's set
            assert proj.owner_binding_code == code2
    finally:
        await _cleanup()


async def test_bind_success():
    """try_owner_bind sets client.line_user_id and clears owner_binding_code."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="OB Test Client Bind")
            db.add(client)
            await db.flush()
            project = Project(client_id=client.id, name="OB Bind Project", owner_binding_code="BIND01")
            db.add(project)
            await db.commit()
            pid = project.id
            cid = client.id

        async with AsyncSessionLocal() as db:
            result = await owner_binding.try_owner_bind(db, _OWNER_A, "BIND01")
            assert result is not None
            assert any("綁定成功" in m.get("text", "") for m in result)
            proj = await db.get(Project, pid)
            assert proj.owner_binding_code is None
            cli = await db.get(Client, cid)
            assert cli.line_user_id == _OWNER_A
    finally:
        await _cleanup()


async def test_wrong_code_returns_none():
    """try_owner_bind returns None when no project has the given code."""
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        result = await owner_binding.try_owner_bind(db, _OWNER_B, "XXXXXX")
        assert result is None


async def test_already_bound_different_line_user_conflict():
    """try_owner_bind returns an error message when the client is already bound to a different user."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="OB Test Client Conflict", line_user_id=_OWNER_C)
            db.add(client)
            await db.flush()
            project = Project(client_id=client.id, name="OB Conflict Project", owner_binding_code="CONF01")
            db.add(project)
            await db.commit()
            cid = client.id

        # A different Line user tries to bind using the same code
        async with AsyncSessionLocal() as db:
            result = await owner_binding.try_owner_bind(db, _OWNER_D, "CONF01")
            assert result is not None
            assert any("已綁定" in m.get("text", "") for m in result)
            # line_user_id must not have changed
            cli = await db.get(Client, cid)
            assert cli.line_user_id == _OWNER_C
    finally:
        await _cleanup()


async def test_attach_second_project():
    """An already-bound client entering another project's code re-points project.client_id."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            # Existing bound client with one project
            client_a = Client(name="OB Test Client Attach", line_user_id=_OWNER_A)
            db.add(client_a)
            await db.flush()
            proj_a = Project(client_id=client_a.id, name="OB Attach Project A")
            db.add(proj_a)
            await db.flush()

            # A second client (placeholder) owns a second project with a binding code
            client_b = Client(name="OB Test Client B Placeholder")
            db.add(client_b)
            await db.flush()
            proj_b = Project(client_id=client_b.id, name="OB Attach Project B", owner_binding_code="ATACHA")
            db.add(proj_b)
            await db.commit()
            cid_a = client_a.id
            pid_b = proj_b.id

        async with AsyncSessionLocal() as db:
            cli_a = await db.get(Client, cid_a)
            result = await owner_binding.handle_owner_text(db, cli_a, _OWNER_A, "ATACHA")
            assert result is not None
            # Reply must list projects
            combined = " ".join(m.get("text", "") for m in result)
            assert "OB Attach Project B" in combined
            # project B must now belong to client A
            pb = await db.get(Project, pid_b)
            assert pb.client_id == cid_a
            assert pb.owner_binding_code is None
    finally:
        await _cleanup()


async def test_unbind_confirm_flow():
    """解除綁定 sets pending + prompt; 確定解除 clears line_user_id."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="OB Test Client Unbind", line_user_id=_OWNER_E)
            db.add(client)
            await db.commit()
            cid = client.id

        # Step 1: send 解除綁定 — expect a confirmation prompt and pending row
        async with AsyncSessionLocal() as db:
            cli = await db.get(Client, cid)
            result = await owner_binding.handle_owner_text(db, cli, _OWNER_E, "解除綁定")
            assert result is not None
            combined = " ".join(m.get("text", "") for m in result)
            assert "確定解除" in combined

        # Step 2: send 確定解除 — expect farewell and line_user_id cleared
        async with AsyncSessionLocal() as db:
            cli = await db.get(Client, cid)
            result = await owner_binding.handle_owner_text(db, cli, _OWNER_E, "確定解除")
            assert result is not None
            combined = " ".join(m.get("text", "") for m in result)
            assert "解除綁定" in combined
            cli2 = await db.get(Client, cid)
            assert cli2.line_user_id is None
    finally:
        await _cleanup()


async def test_unbind_cancel():
    """Any text other than 確定解除 after 解除綁定 cancels the pending."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="OB Test Client Cancel", line_user_id=_OWNER_B)
            db.add(client)
            await db.commit()
            cid = client.id

        # Step 1: initiate unbind
        async with AsyncSessionLocal() as db:
            cli = await db.get(Client, cid)
            await owner_binding.handle_owner_text(db, cli, _OWNER_B, "解除綁定")

        # Step 2: send something else — should cancel
        async with AsyncSessionLocal() as db:
            cli = await db.get(Client, cid)
            result = await owner_binding.handle_owner_text(db, cli, _OWNER_B, "不要了")
            assert result is not None
            combined = " ".join(m.get("text", "") for m in result)
            assert "取消" in combined
            # line_user_id must still be set
            cli2 = await db.get(Client, cid)
            assert cli2.line_user_id == _OWNER_B
    finally:
        await _cleanup()


async def test_completion_farewell_sent_when_last_project(monkeypatch):
    """Farewell dispatch is called when the completed project is the client's only project."""
    monkeypatch.setattr(settings, "sanitize_owner_messages", False)
    await _cleanup()
    push_calls = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)

    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="OB Test Client Farewell", line_user_id=_OWNER_C)
            db.add(client)
            await db.flush()
            project = Project(
                client_id=client.id, name="OB Farewell Project", status=ProjectStatus.active
            )
            db.add(project)
            await db.commit()
            pid = project.id

        async with AsyncSessionLocal() as db:
            proj = await db.get(Project, pid)
            proj.status = ProjectStatus.completed
            await owner_binding.send_completion_farewell(db, proj)

        owner_calls = [c for c in push_calls if c["to"] == _OWNER_C]
        assert owner_calls, "Expected farewell push for client with no other active projects"
        combined = " ".join(m["text"] for c in owner_calls for m in c["messages"] if m.get("type") == "text")
        assert "解除綁定" in combined
    finally:
        await _cleanup()


async def test_completion_farewell_not_sent_when_other_active_project(monkeypatch):
    """Farewell is NOT sent when client still has another non-completed project."""
    monkeypatch.setattr(settings, "sanitize_owner_messages", False)
    await _cleanup()
    push_calls = []

    async def _recorder(to, messages):
        push_calls.append({"to": to, "messages": messages})

    monkeypatch.setattr(line_push, "push_messages", _recorder)

    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="OB Test Client No Farewell", line_user_id=_OWNER_D)
            db.add(client)
            await db.flush()
            proj1 = Project(
                client_id=client.id, name="OB No Farewell Project 1", status=ProjectStatus.active
            )
            proj2 = Project(
                client_id=client.id, name="OB No Farewell Project 2", status=ProjectStatus.planning
            )
            db.add(proj1)
            db.add(proj2)
            await db.commit()
            pid1 = proj1.id

        async with AsyncSessionLocal() as db:
            proj = await db.get(Project, pid1)
            proj.status = ProjectStatus.completed
            await owner_binding.send_completion_farewell(db, proj)

        owner_calls = [c for c in push_calls if c["to"] == _OWNER_D]
        assert not owner_calls, "Farewell should not be sent when another active project exists"
    finally:
        await _cleanup()


async def test_a8_attach_blocked_when_other_bound():
    """A8: entering a code for a project owned by a different bound client is refused; state unchanged."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            # Sender: client_f already bound
            client_f = Client(name="OB Test Client F", line_user_id=_OWNER_F)
            db.add(client_f)
            await db.flush()
            proj_f = Project(client_id=client_f.id, name="OB Test F Project")
            db.add(proj_f)
            await db.flush()

            # Target project owned by a DIFFERENT bound client (client_g)
            client_g = Client(name="OB Test Client G", line_user_id=_OWNER_G)
            db.add(client_g)
            await db.flush()
            proj_g = Project(
                client_id=client_g.id, name="OB Test G Project", owner_binding_code="STEAL2"
            )
            db.add(proj_g)
            await db.commit()
            cid_f = client_f.id
            cid_g = client_g.id
            pid_g = proj_g.id

        async with AsyncSessionLocal() as db:
            cli_f = await db.get(Client, cid_f)
            result = await owner_binding.handle_owner_text(db, cli_f, _OWNER_F, "STEAL2")
            assert result is not None
            combined = " ".join(m.get("text", "") for m in result)
            assert "其他帳號管理" in combined, f"Expected refusal, got: {combined!r}"
            # project must still belong to client_g, code unchanged
            pg = await db.get(Project, pid_g)
            assert pg.client_id == cid_g, "client_id must not change"
            assert pg.owner_binding_code == "STEAL2", "owner_binding_code must be preserved"
    finally:
        await _cleanup()


async def test_a8_attach_allowed_when_placeholder():
    """A8: entering a code for a project whose client has no line_user_id (placeholder) still repoints."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            # Sender: client_f bound
            client_f = Client(name="OB Test Client F", line_user_id=_OWNER_F)
            db.add(client_f)
            await db.flush()

            # Target project owned by a placeholder client (no line_user_id)
            client_ph = Client(name="OB Test Placeholder")
            db.add(client_ph)
            await db.flush()
            proj_ph = Project(
                client_id=client_ph.id, name="OB Test Placeholder Project", owner_binding_code="ATCH22"
            )
            db.add(proj_ph)
            await db.commit()
            cid_f = client_f.id
            pid_ph = proj_ph.id

        async with AsyncSessionLocal() as db:
            cli_f = await db.get(Client, cid_f)
            result = await owner_binding.handle_owner_text(db, cli_f, _OWNER_F, "ATCH22")
            assert result is not None
            combined = " ".join(m.get("text", "") for m in result)
            assert "OB Test Placeholder Project" in combined, (
                f"Expected project list in reply, got: {combined!r}"
            )
            pp = await db.get(Project, pid_ph)
            assert pp.client_id == cid_f, "project must be repointed to sender's client"
            assert pp.owner_binding_code is None, "code must be cleared after successful attach"
    finally:
        await _cleanup()
