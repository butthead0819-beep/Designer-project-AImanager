"""RED-TEAM: try to break the Line flow. Real handlers + real DB + temp data.

Each attack asserts the CURRENT behavior and prints SAFE (handled gracefully)
or ⚠FINDING (a real weakness). Captures outbound; stubs Gemini (quota-free);
purges all temp data before + after.
"""
import asyncio, uuid
from datetime import date, timedelta

import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from app.config import settings
settings.sanitize_owner_messages = False
settings.fragment_merge_seconds = 0  # flush immediately in tests

from sqlalchemy import select, delete
from app.database import AsyncSessionLocal, engine
from app.models.client import Client
from app.models.project import Project, ProjectStatus, Milestone, CrewAssignment
from app.models.staff import StaffMember, StaffRole
from app.models.project_staff import ProjectStaff
from app.models.crew import Crew, BindingStatus
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.pending_comms import PendingComm
from app.models.message_fragment import MessageFragment
from app.services import line_push, identity, owner_binding, crew_handler, verify_handler, llm_client, fragment_buffer

PUSHED = []
async def _cap(to, messages): PUSHED.append((to, messages))
line_push.push_messages = _cap
async def _nofetch(mid): return None
line_push.fetch_message_content = _nofetch
async def _canned(uid, text, db): return "(一般問答略)"
import app.services.line_handler as _lh; _lh.handle_line_message = _canned
# deterministic day parser: sum 「N天」; out-of-range or none -> None
import re as _re
async def _fake_days(text):
    nums = [int(n) for n in _re.findall(r"(-?\d+)\s*天", text)]
    if not nums:
        m = _re.fullmatch(r"\s*(-?\d+)\s*", text)
        nums = [int(m.group(1))] if m else []
    if not nums: return None
    tot = sum(nums)
    return tot if 0 <= tot <= 60 else None
llm_client.parse_remaining_days = _fake_days
crew_handler.llm_client.parse_remaining_days = _fake_days

R = []
def check(desc, ok, kind="SAFE", detail=""):
    R.append(ok); tag = "✅" if ok else "❌"
    lbl = "SAFE" if kind == "SAFE" else "⚠FINDING"
    print(f"  {tag} [{lbl}] {desc}" + (f"  · {detail}" if detail else ""))
def txt(msgs): return " ⏎ ".join(m.get("text", f"[{m.get('type','?')}]") for m in (msgs or []))
TAG = "brk_" + uuid.uuid4().hex[:6]

async def purge():
    async with AsyncSessionLocal() as c:
        from app.models.design_issue import DesignIssue
        crews = (await c.execute(select(Crew).where(Crew.name.like(f"{TAG}%")))).scalars().all()
        for cw in crews:
            await c.execute(delete(CrewReport).where(CrewReport.crew_id == cw.id))
            await c.execute(delete(CrewAssignment).where(CrewAssignment.crew_id == cw.id))
            await c.execute(delete(Crew).where(Crew.id == cw.id))
        projs = (await c.execute(select(Project).where(Project.name.like(f"{TAG}%")))).scalars().all()
        ids = [p.id for p in projs]
        if ids:
            await c.execute(delete(CrewReport).where(CrewReport.project_id.in_(ids)))
            await c.execute(delete(CrewAssignment).where(CrewAssignment.project_id.in_(ids)))
            await c.execute(delete(DesignIssue).where(DesignIssue.project_id.in_(ids)))
            await c.execute(delete(ProjectStaff).where(ProjectStaff.project_id.in_(ids)))
            await c.execute(delete(Milestone).where(Milestone.project_id.in_(ids)))
            await c.execute(delete(Project).where(Project.id.in_(ids)))
        await c.execute(delete(StaffMember).where(StaffMember.name.like(f"{TAG}%")))
        await c.execute(delete(Client).where(Client.name.like(f"{TAG}%")))
        uids = [f"U{TAG}{r}" for r in ("crew", "crew2", "owner", "owner2", "staffA", "staffB", "stranger")]
        await c.execute(delete(PendingComm).where(PendingComm.line_user_id.in_(uids)))
        await c.execute(delete(MessageFragment).where(MessageFragment.line_user_id.in_(uids)))
        await c.commit()

def U(r): return f"U{TAG}{r}"

async def main():
    await engine.dispose()
    await purge()
    async with AsyncSessionLocal() as db:
        # world: two projects, two clients, two contractors (each on own project), one crew on P1
        cA = Client(name=f"{TAG}客A"); cB = Client(name=f"{TAG}客B"); db.add_all([cA, cB]); await db.flush()
        p1 = Project(name=f"{TAG}案一", client_id=cA.id, status=ProjectStatus.active)
        p2 = Project(name=f"{TAG}案二", client_id=cB.id, status=ProjectStatus.active)
        db.add_all([p1, p2]); await db.flush()
        m1 = Milestone(project_id=p1.id, name="水電", sort_order=1); db.add(m1)
        stA = StaffMember(name=f"{TAG}統包A", role=StaffRole.contractor, line_user_id=U("staffA"))
        stB = StaffMember(name=f"{TAG}統包B", role=StaffRole.contractor, line_user_id=U("staffB"))
        db.add_all([stA, stB]); await db.flush()
        db.add_all([ProjectStaff(project_id=p1.id, staff_id=stA.id, role=StaffRole.contractor),
                    ProjectStaff(project_id=p2.id, staff_id=stB.id, role=StaffRole.contractor)])
        crew = Crew(name=f"{TAG}水電班", category="水電", line_user_id=U("crew"), binding_status=BindingStatus.active)
        db.add(crew); await db.flush()
        db.add(CrewAssignment(project_id=p1.id, crew_id=crew.id, crew_name=f"{TAG}水電班",
                              category="水電", date_start=date.today(), date_end=date.today()+timedelta(days=3)))
        # a pending crew for code-reuse test
        pend_crew = Crew(name=f"{TAG}新班", category="木作", binding_code="AAA111", binding_status=BindingStatus.pending)
        db.add(pend_crew); await db.commit()
        IDS = dict(p1=p1.id, p2=p2.id, cA=cA.id, cB=cB.id, crew=crew.id, stA=stA.id, stB=stB.id)

        print("="*74); print(f"RED-TEAM 破壞測試 [{TAG}]"); print("="*74)
        try:
            # A1 綁定碼重用:pending crew 綁定後,他人再輸同碼
            r1 = await crew_handler.try_bind(db, U("crew2"), "AAA111")
            check("A1 首次輸碼綁定成功", "綁定成功" in txt(r1))
            r1b = await crew_handler.try_bind(db, U("stranger"), "AAA111")
            check("A1 同碼再輸→不會重複綁定(碼已清)", "綁定成功" not in txt(r1b), detail=txt(r1b)[:30])

            # A2 大小寫/空白 綁定碼容錯
            pc2 = Crew(name=f"{TAG}班2", binding_code="BBB222", binding_status=BindingStatus.pending); db.add(pc2); await db.commit()
            r2 = await crew_handler.try_bind(db, U("crew2b" ), "  bbb222 ")
            check("A2 綁定碼容錯(小寫+空白)", "綁定成功" in txt(r2))

            # A3 ETC 答覆後 assignment 已刪 → 不崩、不寫
            a = (await db.execute(select(CrewAssignment).where(CrewAssignment.crew_id == crew.id))).scalars().first()
            from app.repositories.pending_comms import set_pending
            await set_pending(db, U("crew"), "crew_etc", str(a.id))
            await db.delete(a); await db.commit()
            crewobj = await db.get(Crew, crew.id)
            try:
                r3 = await crew_handler.handle_crew_text(db, crewobj, "還要3天")
                check("A3 ETC 指向已刪 assignment → 不崩", True)
            except Exception as e:
                check("A3 ETC 指向已刪 assignment → 不崩", False, detail=type(e).__name__)
            # restore an assignment for later
            a2 = CrewAssignment(project_id=p1.id, crew_id=crew.id, crew_name=f"{TAG}水電班",
                                category="水電", date_start=date.today(), date_end=date.today()+timedelta(days=3))
            db.add(a2); await db.commit()

            # A4 天數越界:-5 / 999 → 不寫負數/超大值
            await set_pending(db, U("crew"), "crew_etc", str(a2.id))
            await crew_handler.handle_crew_text(db, await db.get(Crew, crew.id), "還要-5天")
            await db.refresh(a2)
            check("A4 負天數不被寫入", a2.remaining_days in (None,), kind="SAFE", detail=f"rd={a2.remaining_days}")
            await set_pending(db, U("crew"), "crew_etc", str(a2.id))
            await crew_handler.handle_crew_text(db, await db.get(Crew, crew.id), "還要999天")
            await db.refresh(a2)
            check("A4 超大天數不被寫入(>60)", a2.remaining_days is None, detail=f"rd={a2.remaining_days}")

            # A5 碎片洪水:100 段 → flush 不崩
            await set_pending(db, U("crew"), "crew_etc", str(a2.id))
            for i in range(100):
                await fragment_buffer.append(db, U("crew"), "crew_etc", f"第{i}段", reply_token=None)
            try:
                await fragment_buffer.flush_buffer(U("crew"))
                check("A5 100 段碎片 flush 不崩", True)
            except Exception as e:
                check("A5 100 段碎片 flush 不崩", False, detail=type(e).__name__)

            # A6 ETC 待答中傳「今天去哪」→ 會被緩衝→flush 解析失敗→不遺失(最終有回覆)
            await set_pending(db, U("crew"), "crew_etc", str(a2.id))
            kindp = await fragment_buffer.is_bufferable(db, U("crew"))
            check("A6 ETC 待答中『今天去哪』被緩衝(不即時答)", kindp == "crew_etc", kind="SAFE",
                  detail=f"buffer kind={kindp}(延後8秒後解析失敗才走排程,UX 取捨)")

            # A7 跨案審查:統包B 審 統包A 案場的回報
            rep = CrewReport(project_id=p1.id, crew_id=crew.id, photos=["x"], status=CrewReportStatus.pending_review)
            db.add(rep); await db.commit(); await db.refresh(rep)
            r7 = await verify_handler.handle_verify_postback(db, await db.get(StaffMember, stB.id), "approve", str(rep.id))
            await db.refresh(rep)
            allowed = rep.status == CrewReportStatus.approved
            check("A7 非本案統包不能審查別案回報", not allowed, kind="FINDING",
                  detail="統包B 成功核准了案一的回報" if allowed else "被擋")

            # A8 業主用他案的碼把別人案場搬到自己名下(客B 已綁定 → 真實攻擊)
            cAobj = await db.get(Client, cA.id); cAobj.line_user_id = U("owner")
            cBobj = await db.get(Client, cB.id); cBobj.line_user_id = U("owner2"); await db.commit()
            code2 = await owner_binding.generate_code(db, p2)  # p2 屬於 已綁定的 客B
            r8 = await owner_binding.handle_owner_text(db, await db.get(Client, cA.id), U("owner"), code2)
            p2r = await db.get(Project, p2.id)
            stolen = p2r.client_id == cA.id
            check("A8 業主不能用碼把他人案場搬走", not stolen, kind="FINDING",
                  detail="客A 用碼把客B的案二搬到自己名下" if stolen else "被擋")

            # A9 重複審查
            rep2 = CrewReport(project_id=p1.id, crew_id=crew.id, photos=["x"], status=CrewReportStatus.pending_review)
            db.add(rep2); await db.commit(); await db.refresh(rep2)
            await verify_handler.handle_verify_postback(db, await db.get(StaffMember, stA.id), "approve", str(rep2.id))
            r9 = await verify_handler.handle_verify_postback(db, await db.get(StaffMember, stA.id), "approve", str(rep2.id))
            check("A9 重複審查被擋", "處理過" in txt(r9))

            # A10 解綁確認不被碎訊緩衝(即時)
            cAobj = await db.get(Client, cA.id)
            await owner_binding.handle_owner_text(db, cAobj, U("owner"), "解除綁定")
            kbuf = await fragment_buffer.is_bufferable(db, U("owner"))
            check("A10 unbind 待確認不進碎訊緩衝", kbuf is None, kind="SAFE", detail=f"buffer={kbuf}")

            # A11 空白/emoji 訊息不崩
            try:
                await crew_handler.handle_crew_text(db, await db.get(Crew, crew.id), "   ")
                await crew_handler.handle_crew_text(db, await db.get(Crew, crew.id), "😀🔧")
                check("A11 空白/emoji 訊息不崩", True)
            except Exception as e:
                check("A11 空白/emoji 訊息不崩", False, detail=type(e).__name__)

            # A13 工班偽造 pick_project 把回報掛到沒派工的案(crew 版 A7)
            from app.models.crew_report import CrewReport as _CR, CrewReportStatus as _CRS
            # crew 只在 p1 有派工(a2);p2 無其派工。建 awaiting_project 報告後 pick p2
            _rep = _CR(crew_id=crew.id, photos=["x"], status=_CRS.awaiting_project)
            db.add(_rep); await db.commit(); await db.refresh(_rep)
            crewobj2 = await db.get(Crew, crew.id)
            r13 = await crew_handler.handle_pick_project(db, crewobj2, str(_rep.id), str(p2.id))
            await db.refresh(_rep)
            landed = _rep.project_id == p2.id
            check("A13 工班不能把回報掛到沒派工的案", not landed, kind="FINDING",
                  detail="回報被掛到 p2(無派工)" if landed else "被擋")

            # A14/A15 時間窗口:已結案 / 未開工 的工種不能回報
            from app.models.crew_report import CrewReport as _CR2, CrewReportStatus as _CRS2
            _aw = (await db.execute(select(CrewAssignment).where(CrewAssignment.crew_id==crew.id))).scalars().first()
            crewW = await db.get(Crew, crew.id)
            # A14 已結案
            _aw.status="done"; await db.commit()
            n_before=len((await db.execute(select(_CR2).where(_CR2.crew_id==crew.id))).scalars().all())
            r14=await crew_handler.handle_crew_image(db, crewW, "mA14", "")
            n_after=len((await db.execute(select(_CR2).where(_CR2.crew_id==crew.id))).scalars().all())
            check("A14 已結案工種不能回報", ("結案" in txt(r14)) and n_after==n_before, kind="FINDING", detail=txt(r14)[:24])
            # A15 未開工(進場日在未來)
            _aw.status="scheduled"; _aw.date_start=date.today()+timedelta(days=5); _aw.date_end=date.today()+timedelta(days=8); await db.commit()
            n_before=len((await db.execute(select(_CR2).where(_CR2.crew_id==crew.id))).scalars().all())
            r15=await crew_handler.handle_crew_image(db, crewW, "mA15", "")
            n_after=len((await db.execute(select(_CR2).where(_CR2.crew_id==crew.id))).scalars().all())
            check("A15 未開工工種不能回報", ("進場" in txt(r15) or "還沒開工" in txt(r15)) and n_after==n_before, kind="FINDING", detail=txt(r15)[:24])
            # 還原窗口以免影響後續(A12 無關)
            _aw.status="scheduled"; _aw.date_start=date.today(); await db.commit()

            # A12 護欄:crew→client dispatch
            from app.services.comms_dispatch import dispatch, DispatchStatus
            from app.services.comms_policy import Role, MessageType
            res = await dispatch(Role.crew, Role.client, MessageType.progress_report, [line_push.text_msg("x")], to=U("owner"))
            check("A12 工班→業主 dispatch 被擋", res.status == DispatchStatus.blocked)
        finally:
            await db.rollback(); await purge()
            print("\n🧹 已清除破壞測試資料")
    print("="*74); print(f"SAFE/處理正確: {sum(R)}/{len(R)}"); print("="*74)
    import sys as _sys; _sys.exit(0 if sum(R) == len(R) else 1)

asyncio.run(main())
