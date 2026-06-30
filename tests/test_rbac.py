"""Unit tests locking in the RBAC role-gating logic in app/auth.py."""
import pytest
import httpx
from fastapi import HTTPException
from sqlalchemy import delete

from app.auth import current_staff, require_role, require_user
from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.main import app
from app.models.client import Client
from app.models.cost import CostItem
from app.models.project import Project
from app.models.staff import StaffMember, StaffRole


# ---------------------------------------------------------------------------
# Existing baseline tests (kept as-is)
# ---------------------------------------------------------------------------

async def test_require_role_allows_when_staff_none():
    guard = require_role(StaffRole.designer)
    result = await guard(staff=None)
    assert result is None


async def test_require_role_allows_matching_role():
    staff = StaffMember(name="Amy", role=StaffRole.designer, email="amy@example.com")
    guard = require_role(StaffRole.designer)
    result = await guard(staff=staff)
    assert result is staff


async def test_require_role_forbids_wrong_role():
    staff = StaffMember(name="Bob", role=StaffRole.contractor, email="bob@example.com")
    guard = require_role(StaffRole.designer)
    with pytest.raises(HTTPException) as exc:
        await guard(staff=staff)
    assert exc.value.status_code == 403


async def test_current_staff_none_when_no_user():
    result = await current_staff(user=None, db=None)
    assert result is None


# ---------------------------------------------------------------------------
# RBAC enforce flag matrix — 5 explicit cases with monkeypatch
# ---------------------------------------------------------------------------

async def test_rbac_off_none_allows(monkeypatch):
    """OFF + staff=None → passthrough (demo compat)."""
    monkeypatch.setattr(settings, "rbac_enforce", False)
    guard = require_role(StaffRole.designer)
    result = await guard(staff=None)
    assert result is None


async def test_rbac_on_none_forbids(monkeypatch):
    """ON + staff=None → 403 (unregistered account blocked)."""
    monkeypatch.setattr(settings, "rbac_enforce", True)
    guard = require_role(StaffRole.designer)
    with pytest.raises(HTTPException) as exc:
        await guard(staff=None)
    assert exc.value.status_code == 403


async def test_rbac_on_wrong_role_forbids(monkeypatch):
    """ON + wrong role → 403."""
    monkeypatch.setattr(settings, "rbac_enforce", True)
    staff = StaffMember(name="Carol", role=StaffRole.designer)
    guard = require_role(StaffRole.contractor)
    with pytest.raises(HTTPException) as exc:
        await guard(staff=staff)
    assert exc.value.status_code == 403


async def test_rbac_on_right_role_allows(monkeypatch):
    """ON + matching role → allowed."""
    monkeypatch.setattr(settings, "rbac_enforce", True)
    staff = StaffMember(name="Dave", role=StaffRole.contractor)
    guard = require_role(StaffRole.contractor)
    result = await guard(staff=staff)
    assert result is staff


async def test_rbac_off_wrong_role_forbids(monkeypatch):
    """OFF + wrong role → 403 (role-mismatch always denies regardless of flag)."""
    monkeypatch.setattr(settings, "rbac_enforce", False)
    staff = StaffMember(name="Eve", role=StaffRole.designer)
    guard = require_role(StaffRole.contractor)
    with pytest.raises(HTTPException) as exc:
        await guard(staff=staff)
    assert exc.value.status_code == 403


# ---------------------------------------------------------------------------
# Email alignment idempotency test (Step 5)
# ---------------------------------------------------------------------------

async def test_seed_staff_emails_idempotent():
    """align_staff_emails sets email and is safe to run twice."""
    from scripts.seed_staff_emails import align_staff_emails

    await engine.dispose()
    seeded_id = None
    async with AsyncSessionLocal() as db:
        staff = StaffMember(name="AlignTest Staff", role=StaffRole.designer, active=True)
        db.add(staff)
        await db.commit()
        await db.refresh(staff)
        seeded_id = staff.id

    mappings = {"AlignTest Staff": "Align@Example.COM"}
    try:
        # First run — should update
        await engine.dispose()
        async with AsyncSessionLocal() as db:
            results = await align_staff_emails(db, mappings)
        assert any(
            r["name"] == "AlignTest Staff" and r["email"] == "align@example.com"
            for r in results
        ), f"Unexpected results: {results}"

        await engine.dispose()
        async with AsyncSessionLocal() as db:
            row = await db.get(StaffMember, seeded_id)
            assert row.email == "align@example.com"

        # Second run — idempotent, same email
        await engine.dispose()
        async with AsyncSessionLocal() as db:
            results2 = await align_staff_emails(db, mappings)
        assert any(
            r["name"] == "AlignTest Staff" and r["email"] == "align@example.com"
            for r in results2
        ), f"Unexpected results on second run: {results2}"

        await engine.dispose()
        async with AsyncSessionLocal() as db:
            row2 = await db.get(StaffMember, seeded_id)
            assert row2.email == "align@example.com"
    finally:
        await engine.dispose()
        async with AsyncSessionLocal() as db:
            await db.execute(delete(StaffMember).where(StaffMember.id == seeded_id))
            await db.commit()
        await engine.dispose()


# ---------------------------------------------------------------------------
# Costs finance integration test (Step 6)
# ---------------------------------------------------------------------------

async def test_costs_finance_rbac_enforce(monkeypatch):
    """With rbac_enforce=True: designer→403, contractor→201 on POST /costs/items."""
    monkeypatch.setattr(settings, "rbac_enforce", True)

    await engine.dispose()
    ids: dict = {}
    async with AsyncSessionLocal() as db:
        client = Client(name="RBAC Finance Client")
        db.add(client)
        await db.flush()
        project = Project(client_id=client.id, name="RBAC Finance Project")
        db.add(project)
        await db.commit()
        ids["client_id"] = client.id
        ids["project_id"] = project.id

    designer = StaffMember(name="Finance Designer", role=StaffRole.designer)
    contractor = StaffMember(name="Finance Contractor", role=StaffRole.contractor)

    try:
        # Case A: designer is not in [contractor] → 403
        app.dependency_overrides[require_user] = lambda: None
        app.dependency_overrides[current_staff] = lambda: designer
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            resp_a = await c.post(
                f"/api/projects/{ids['project_id']}/costs/items",
                json={"name": "Test cost", "estimated_amount": 1000},
            )
        assert resp_a.status_code == 403, (
            f"designer should get 403, got {resp_a.status_code}: {resp_a.text}"
        )

        # Case B: contractor matches [contractor] → 201
        app.dependency_overrides[current_staff] = lambda: contractor
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            resp_b = await c.post(
                f"/api/projects/{ids['project_id']}/costs/items",
                json={"name": "Test cost", "estimated_amount": 1000},
            )
        assert resp_b.status_code == 201, (
            f"contractor should get 201, got {resp_b.status_code}: {resp_b.text}"
        )
    finally:
        app.dependency_overrides.pop(require_user, None)
        app.dependency_overrides.pop(current_staff, None)
        await engine.dispose()
        async with AsyncSessionLocal() as db:
            await db.execute(delete(CostItem).where(CostItem.project_id == ids["project_id"]))
            await db.execute(delete(Project).where(Project.id == ids["project_id"]))
            await db.execute(delete(Client).where(Client.id == ids["client_id"]))
            await db.commit()
        await engine.dispose()


# ---------------------------------------------------------------------------
# Finance READ gate — designer is now blocked even on GETs
# ---------------------------------------------------------------------------

async def test_costs_finance_read_rbac(monkeypatch):
    """With rbac_enforce=True: designer→403, contractor→200 on GET /costs/change-orders."""
    monkeypatch.setattr(settings, "rbac_enforce", True)

    await engine.dispose()
    ids: dict = {}
    async with AsyncSessionLocal() as db:
        client = Client(name="Read RBAC Client")
        db.add(client)
        await db.flush()
        project = Project(client_id=client.id, name="Read RBAC Project")
        db.add(project)
        await db.commit()
        ids["client_id"] = client.id
        ids["project_id"] = project.id

    designer = StaffMember(name="Read Designer", role=StaffRole.designer)
    contractor = StaffMember(name="Read Contractor", role=StaffRole.contractor)

    try:
        # designer cannot read finance
        app.dependency_overrides[require_user] = lambda: None
        app.dependency_overrides[current_staff] = lambda: designer
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            resp_a = await c.get(
                f"/api/projects/{ids['project_id']}/costs/change-orders"
            )
        assert resp_a.status_code == 403, (
            f"designer should get 403, got {resp_a.status_code}: {resp_a.text}"
        )

        # contractor can read finance
        app.dependency_overrides[current_staff] = lambda: contractor
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            resp_b = await c.get(
                f"/api/projects/{ids['project_id']}/costs/change-orders"
            )
        assert resp_b.status_code == 200, (
            f"contractor should get 200, got {resp_b.status_code}: {resp_b.text}"
        )
    finally:
        app.dependency_overrides.pop(require_user, None)
        app.dependency_overrides.pop(current_staff, None)
        await engine.dispose()
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Project).where(Project.id == ids["project_id"]))
            await db.execute(delete(Client).where(Client.id == ids["client_id"]))
            await db.commit()
        await engine.dispose()


async def test_costs_finance_demo_safety(monkeypatch):
    """Demo safety: rbac_enforce=False + current_staff=None → finance GET passes through."""
    monkeypatch.setattr(settings, "rbac_enforce", False)

    await engine.dispose()
    ids: dict = {}
    async with AsyncSessionLocal() as db:
        client = Client(name="Demo Safety Client")
        db.add(client)
        await db.flush()
        project = Project(client_id=client.id, name="Demo Safety Project")
        db.add(project)
        await db.commit()
        ids["client_id"] = client.id
        ids["project_id"] = project.id

    try:
        app.dependency_overrides[require_user] = lambda: None
        app.dependency_overrides[current_staff] = lambda: None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            resp = await c.get(
                f"/api/projects/{ids['project_id']}/costs/change-orders"
            )
        assert resp.status_code == 200, (
            f"demo (unaligned) should get 200, got {resp.status_code}: {resp.text}"
        )
    finally:
        app.dependency_overrides.pop(require_user, None)
        app.dependency_overrides.pop(current_staff, None)
        await engine.dispose()
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Project).where(Project.id == ids["project_id"]))
            await db.execute(delete(Client).where(Client.id == ids["client_id"]))
            await db.commit()
        await engine.dispose()
