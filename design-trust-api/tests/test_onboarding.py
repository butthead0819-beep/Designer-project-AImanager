"""Unit tests for role onboarding guides.

Verifies each guide is emitted at the right trigger and contains the
required example strings.  Owner and crew tests are DB-backed (requires
Postgres).  Staff test asserts on the constant + a direct webhook reference.
asyncio_mode=auto (pyproject.toml) — no decorator needed on async test fns.
"""
from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.crew import BindingStatus, Crew
from app.models.project import Project
from app.config import settings
from app.services import onboarding, owner_binding
from app.services.crew_handler import try_bind
from app.routers import line_webhook

_OWNER_OB = "U_onb_test_owner"
_CREW_OB = "U_onb_test_crew"


# ── helpers ──────────────────────────────────────────────────────────────────

async def _cleanup() -> None:
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        client = (
            await db.execute(select(Client).where(Client.line_user_id == _OWNER_OB))
        ).scalar_one_or_none()
        if client:
            await db.execute(delete(Project).where(Project.client_id == client.id))
            await db.delete(client)
        for name_prefix in ("ONB Test",):
            rows = (
                await db.execute(
                    select(Client).where(Client.name.like(f"{name_prefix}%"))
                )
            ).scalars().all()
            for c in rows:
                await db.execute(delete(Project).where(Project.client_id == c.id))
                await db.delete(c)
        crew = (
            await db.execute(select(Crew).where(Crew.line_user_id == _CREW_OB))
        ).scalar_one_or_none()
        if crew:
            await db.delete(crew)
        pending_crews = (
            await db.execute(
                select(Crew).where(Crew.binding_code == "ONBCR1")
            )
        ).scalars().all()
        for c in pending_crews:
            await db.delete(c)
        await db.commit()


# ── constant sanity tests (no DB) ────────────────────────────────────────────

def test_guides_are_nonempty():
    assert onboarding.OWNER_GUIDE.strip()
    assert onboarding.CREW_GUIDE.strip()
    assert onboarding.STAFF_GUIDE.strip()


def test_guides_line_count():
    for name, guide in [
        ("OWNER_GUIDE", onboarding.OWNER_GUIDE),
        ("CREW_GUIDE", onboarding.CREW_GUIDE),
        ("STAFF_GUIDE", onboarding.STAFF_GUIDE),
    ]:
        lines = guide.splitlines()
        assert len(lines) <= 12, f"{name} has {len(lines)} lines (limit 12)"


def test_owner_guide_contains_example():
    assert "進度到哪" in onboarding.OWNER_GUIDE
    assert "解除綁定" in onboarding.OWNER_GUIDE


def test_crew_guide_contains_example():
    assert "今天去哪" in onboarding.CREW_GUIDE


def test_staff_guide_contains_examples():
    assert "新增工班" in onboarding.STAFF_GUIDE
    assert "通過並完成" in onboarding.STAFF_GUIDE or "通過" in onboarding.STAFF_GUIDE
    assert "退回" in onboarding.STAFF_GUIDE


def test_staff_fallback_returns_staff_guide():
    """line_webhook text routing staff fallback must return the STAFF_GUIDE constant."""
    import inspect

    # Staff text routing lives in route_text (extracted from _route_message for buffering support)
    src = inspect.getsource(line_webhook.route_text)
    assert "onboarding.STAFF_GUIDE" in src, (
        "Staff fallback in route_text must reference onboarding.STAFF_GUIDE"
    )


# ── DB-backed trigger tests ───────────────────────────────────────────────────

async def test_owner_bind_reply_contains_guide(monkeypatch):
    """After a successful owner bind, the reply includes 綁定成功 and the OWNER_GUIDE example."""
    monkeypatch.setattr(settings, "sanitize_owner_messages", False)
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            client = Client(name="ONB Test Client Owner")
            db.add(client)
            await db.flush()
            project = Project(
                client_id=client.id, name="ONB Owner Project", owner_binding_code="ONBOWN"
            )
            db.add(project)
            await db.commit()

        async with AsyncSessionLocal() as db:
            result = await owner_binding.try_owner_bind(db, _OWNER_OB, "ONBOWN")

        assert result is not None, "try_owner_bind should return a reply"
        combined = " ".join(m.get("text", "") for m in result)
        assert "綁定成功" in combined
        assert "進度到哪" in combined, "OWNER_GUIDE example '進度到哪' must appear in bind reply"
    finally:
        await _cleanup()


async def test_crew_bind_reply_contains_guide():
    """After a successful crew bind, the reply includes 綁定成功 and the CREW_GUIDE example."""
    await _cleanup()
    try:
        async with AsyncSessionLocal() as db:
            crew = Crew(
                name="ONB Test Crew",
                binding_code="ONBCR1",
                binding_status=BindingStatus.pending,
            )
            db.add(crew)
            await db.commit()

        async with AsyncSessionLocal() as db:
            result = await try_bind(db, _CREW_OB, "ONBCR1")

        assert result is not None
        combined = " ".join(m.get("text", "") for m in result)
        assert "綁定成功" in combined
        assert "今天去哪" in combined, "CREW_GUIDE example '今天去哪' must appear in bind reply"
    finally:
        await _cleanup()
