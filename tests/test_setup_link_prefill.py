"""創辦人預填連結 → 精靈 GET 回 prefill（設計文件 T9 回歸）。

驗證:create_setup_link 為某統包簽發帶 prefill 的權杖並回 wizard URL;
get_wizard_initial 用該權杖回傳 prefill,統包開頁即見已填。dependency+handler 直呼,
避開 ASGI 池跨 loop flake;起始 engine.dispose() 取當前 loop 新池。
"""
import os
import uuid

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.project import CrewAssignment, Milestone, Project
from app.models.project_staff import ProjectStaff
from app.models.setup_token import SetupToken
from app.models.staff import StaffMember, StaffRole
from app.routers.setup_links import SetupLinkRequest, create_setup_link
from app.routers.setup_wizard import get_wizard_initial

_TAG = "PREF_" + uuid.uuid4().hex[:6]


async def _cleanup(*staff_ids):
    async with AsyncSessionLocal() as db:
        for p in (await db.execute(select(Project).where(Project.name.like(f"{_TAG}%")))).scalars().all():
            for M in (CrewAssignment, Milestone, ProjectStaff):
                await db.execute(delete(M).where(M.project_id == p.id))
            await db.execute(delete(SetupToken).where(SetupToken.project_id == p.id))
            await db.execute(delete(Project).where(Project.id == p.id))
        for sid in staff_ids:
            await db.execute(delete(SetupToken).where(SetupToken.staff_id == sid))
            await db.execute(delete(StaffMember).where(StaffMember.id == sid))
        await db.execute(delete(Client).where(Client.name.like(f"{_TAG}%")))
        await db.commit()


async def test_founder_prefilled_link_hydrates_wizard():
    os.environ["WEB_BASE_URL"] = "https://example.test"  # 讓 resolve_web_base_url 有值(不 fail-fast)
    await engine.dispose()
    await _cleanup()
    staff_id = None
    try:
        async with AsyncSessionLocal() as db:
            staff = StaffMember(name=f"{_TAG}統包", role=StaffRole.contractor, line_user_id=f"U{_TAG}")
            db.add(staff); await db.flush()
            staff_id = staff.id
            await db.commit()

        async with AsyncSessionLocal() as db:
            body = SetupLinkRequest(
                contractor_staff_id=staff_id,
                project_name=f"{_TAG}案", address="信義路", owner_name=f"{_TAG}王先生",
                trades=[{"crew_id": None, "crew_name": f"{_TAG}水電", "category": "水電",
                         "date_start": "2026-10-01", "date_end": "2026-10-05"}],
            )
            link = await create_setup_link(body=body, db=db)

        assert link["url"].startswith("https://example.test/setup/"), link["url"]
        token_str = link["token"]

        # 統包開頁：GET 回 prefill
        async with AsyncSessionLocal() as db:
            init = await get_wizard_initial(token_str=token_str, db=db)
        pf = init["prefill"]
        assert pf is not None, "prefill 應被回傳"
        assert pf["project_name"] == f"{_TAG}案"
        assert pf["owner_name"] == f"{_TAG}王先生"
        assert pf["address"] == "信義路"
        assert len(pf["trades"]) == 1 and pf["trades"][0]["category"] == "水電"
        assert pf["trades"][0]["date_start"] == "2026-10-01"
    finally:
        os.environ.pop("WEB_BASE_URL", None)
        await _cleanup(staff_id)


async def test_setup_link_requires_contractor():
    os.environ["WEB_BASE_URL"] = "https://example.test"
    await engine.dispose()
    await _cleanup()
    staff_id = None
    try:
        from fastapi import HTTPException
        async with AsyncSessionLocal() as db:
            designer = StaffMember(name=f"{_TAG}設計師", role=StaffRole.designer, line_user_id=f"U{_TAG}D")
            db.add(designer); await db.flush()
            staff_id = designer.id
            await db.commit()
        async with AsyncSessionLocal() as db:
            raised = False
            try:
                await create_setup_link(body=SetupLinkRequest(contractor_staff_id=staff_id, project_name="x", owner_name="y"), db=db)
            except HTTPException as e:
                raised = e.status_code == 422
            assert raised, "非統包不得簽發預填連結"
    finally:
        os.environ.pop("WEB_BASE_URL", None)
        await _cleanup(staff_id)
