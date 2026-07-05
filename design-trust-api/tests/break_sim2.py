"""RED-TEAM v2: 時間 × 空間 × 工班 × 角色 矩陣的新接縫(修補後回歸版)。
延續 break_sim.py 的手法(真 handler + 真 DB + 臨時資料 + 捕捉 outbound + 前後清除)。
聚焦角色動作分權 / 提問路由 / 死信 / 雙 pending 競態 / 健壯性。"""
import asyncio, uuid
from datetime import date, timedelta

import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from app.config import settings
settings.sanitize_owner_messages = False
settings.fragment_merge_seconds = 0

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
from app.models.design_issue import DesignIssue, DesignIssueStatus
from app.repositories.pending_comms import set_pending, peek_pending
from app.services import line_push, owner_binding, crew_handler, verify_handler, llm_client, owner_qa
from app.routers.line_webhook import route_text

PUSHED = []
async def _cap(to, messages): PUSHED.append((to, messages))
line_push.push_messages = _cap
async def _nofetch(mid): return None
line_push.fetch_message_content = _nofetch
async def _canned(uid, text, db): return "(一般問答略)"
import app.services.line_handler as _lh; _lh.handle_line_message = _canned
import re as _re
async def _fake_days(text):
    nums = [int(n) for n in _re.findall(r"(-?\d+)\s*天", text)]
    if not nums:
        m = _re.fullmatch(r"\s*(-?\d+)\s*", text); nums = [int(m.group(1))] if m else []
    if not nums: return None
    tot = sum(nums); return tot if 0 <= tot <= 60 else None
llm_client.parse_remaining_days = _fake_days
crew_handler.llm_client.parse_remaining_days = _fake_days

R = []
def check(desc, ok, kind="SAFE", detail=""):
    R.append(ok); tag = "✅" if ok else "❌"
    lbl = {"SAFE": "SAFE", "FINDING": "⚠FINDING", "DESIGN": "◇DESIGN"}[kind]
    print(f"  {tag} [{lbl}] {desc}" + (f"  · {detail}" if detail else ""))
def txt(msgs): return " ⏎ ".join(m.get("text", f"[{m.get('type','?')}]") for m in (msgs or []))
def flat(msgs): return " ".join(str(m) for m in (msgs or []))
TAG = "brk2_" + uuid.uuid4().hex[:6]
def U(r): return f"U{TAG}{r}"

async def purge():
    async with AsyncSessionLocal() as c:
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
        uids = [U(r) for r in ("crew", "crewB", "owner", "ownerNoDsn", "contractor", "contractor3", "designer")]
        await c.execute(delete(PendingComm).where(PendingComm.line_user_id.in_(uids)))
        await c.execute(delete(MessageFragment).where(MessageFragment.line_user_id.in_(uids)))
        await c.commit()

async def main():
    await engine.dispose(); await purge()
    async with AsyncSessionLocal() as db:
        # 世界:案一(設計師+統包+水電/泥作班), 案三(只有統包,無設計師)
        cA = Client(name=f"{TAG}客A", line_user_id=U("owner"))
        cC = Client(name=f"{TAG}客C", line_user_id=U("ownerNoDsn"))
        db.add_all([cA, cC]); await db.flush()
        p1 = Project(name=f"{TAG}案一", client_id=cA.id, status=ProjectStatus.active)
        p3 = Project(name=f"{TAG}案三(無設計師)", client_id=cC.id, status=ProjectStatus.active)
        db.add_all([p1, p3]); await db.flush()
        m1 = Milestone(project_id=p1.id, name="水電", sort_order=1); db.add(m1)
        contractor = StaffMember(name=f"{TAG}統包", role=StaffRole.contractor, line_user_id=U("contractor"))
        contractor3 = StaffMember(name=f"{TAG}統包三", role=StaffRole.contractor, line_user_id=U("contractor3"))
        designer = StaffMember(name=f"{TAG}設計師", role=StaffRole.designer, line_user_id=U("designer"))
        db.add_all([contractor, contractor3, designer]); await db.flush()
        db.add_all([
            ProjectStaff(project_id=p1.id, staff_id=contractor.id, role=StaffRole.contractor),
            ProjectStaff(project_id=p1.id, staff_id=designer.id, role=StaffRole.designer),
            ProjectStaff(project_id=p3.id, staff_id=contractor3.id, role=StaffRole.contractor),  # 案三只有統包
        ])
        crew = Crew(name=f"{TAG}水電班", category="水電", line_user_id=U("crew"), binding_status=BindingStatus.active)
        crewB = Crew(name=f"{TAG}泥作班", category="泥作", line_user_id=U("crewB"), binding_status=BindingStatus.active)
        db.add_all([crew, crewB]); await db.flush()
        db.add(CrewAssignment(project_id=p1.id, crew_id=crew.id, crew_name=f"{TAG}水電班",
                              category="水電", date_start=date.today(), date_end=date.today()+timedelta(days=3)))
        db.add(CrewAssignment(project_id=p1.id, crew_id=crewB.id, crew_name=f"{TAG}泥作班",
                              category="泥作", date_start=date.today(), date_end=date.today()+timedelta(days=5)))
        await db.commit()

        print("="*74); print(f"RED-TEAM v2 矩陣接縫(修補後) [{TAG}]"); print("="*74)
        try:
            # B1 角色分權:設計師(本案 ProjectStaff)不應能核准/標記完工工程回報
            rep = CrewReport(project_id=p1.id, crew_id=crew.id, milestone_id=m1.id,
                             photos=["x"], status=CrewReportStatus.pending_review)
            db.add(rep); await db.commit(); await db.refresh(rep)
            r1 = await verify_handler.handle_verify_postback(db, await db.get(StaffMember, designer.id),
                                                             "approve_complete", str(rep.id))
            await db.refresh(rep)
            dsn_blocked = rep.status == CrewReportStatus.pending_review and "統包" in txt(r1)
            check("B1 設計師不能核准/標記完工(審查鎖統包)", dsn_blocked, kind="FINDING",
                  detail="被擋並提示統包負責" if dsn_blocked else f"未擋:status={rep.status.value}")
            # 統包仍可正常審查
            r1c = await verify_handler.handle_verify_postback(db, await db.get(StaffMember, contractor.id),
                                                              "approve", str(rep.id))
            await db.refresh(rep)
            check("B1b 統包審查不受影響", rep.status == CrewReportStatus.approved, detail=txt(r1c)[:20])

            # B2 雙 pending 競態:統包先退回某報告(staff_reject),稍後被轉來業主提問(designer_answer 較新)
            #    → 統包打字應被當成『回答業主』(最新狀態),而非退回理由
            rep2 = CrewReport(project_id=p1.id, crew_id=crew.id, photos=["x"], status=CrewReportStatus.pending_review)
            db.add(rep2); await db.commit(); await db.refresh(rep2)
            issue2 = DesignIssue(project_id=p1.id, title="牆面何時可拆", detail="牆面何時可拆", status=DesignIssueStatus.open)
            db.add(issue2); await db.commit(); await db.refresh(issue2)
            await set_pending(db, U("contractor"), "staff_reject", str(rep2.id))    # 較早
            await asyncio.sleep(0.01)
            await set_pending(db, U("contractor"), "designer_answer", str(issue2.id))  # 較新
            # _flush_mode=True 模擬碎訊 debounce 後的實際處理路徑(此處才跑 recency 分權)
            await route_text(db, "staff", await db.get(StaffMember, contractor.id),
                             U("contractor"), "牆面上午可拆", _flush_mode=True)
            await db.refresh(issue2); await db.refresh(rep2)
            routed_answer = issue2.status == DesignIssueStatus.answered and rep2.status == CrewReportStatus.pending_review
            check("B2 最新 pending 優先:回答不被舊 staff_reject 吃掉", routed_answer, kind="FINDING",
                  detail=f"issue={issue2.status.value} rep2={rep2.status.value}")

            # B3 無設計師的案:業主提問應落給統包,不再是死信 / 假承諾
            PUSHED.clear()
            await owner_qa.handle_owner_image(db, await db.get(Client, cC.id), "mNoDsn", U("ownerNoDsn"))
            r3 = await owner_qa.handle_owner_text(db, U("ownerNoDsn"), "這面牆能不能改成玻璃隔間?")
            notified_c3 = any(t == U("contractor3") for t, _ in PUSHED)
            pend_c3 = await peek_pending(db, U("contractor3"), "designer_answer")
            check("B3 無設計師案:業主提問改落統包(非死信)", notified_c3 and pend_c3 is not None, kind="FINDING",
                  detail=f"統包被通知={notified_c3} 待回覆已設={pend_c3 is not None}")

            # B4 路由:業主照片+文字問題仍先進設計師,但附『轉統包』按鈕
            PUSHED.clear()
            await owner_qa.handle_owner_image(db, await db.get(Client, cA.id), "mWall", U("owner"))
            await owner_qa.handle_owner_text(db, U("owner"), "這道牆什麼時候拆?幾號能拆完?")
            to_designer = [m for t, m in PUSHED if t == U("designer")]
            has_fwd_btn = any("fwd_contractor" in flat(m) for m in to_designer)
            check("B4 設計師收到提問且附『轉統包』按鈕", bool(to_designer) and has_fwd_btn, kind="DESIGN",
                  detail="工程時程問題先到設計師,可一鍵轉統包")

            # B4b 設計師按『轉統包』→ 統包被通知 + 回覆責任轉移, 設計師 pending 清掉
            issue_fwd = (await db.execute(select(DesignIssue).where(
                DesignIssue.project_id == p1.id, DesignIssue.title.like("%拆%"),
                DesignIssue.status == DesignIssueStatus.open))).scalars().first()
            PUSHED.clear()
            r4b = await owner_qa.forward_to_contractor(db, await db.get(StaffMember, designer.id), str(issue_fwd.id))
            to_contractor = any(t == U("contractor") for t, _ in PUSHED)
            dsn_cleared = await peek_pending(db, U("designer"), "designer_answer") is None
            con_holds = await peek_pending(db, U("contractor"), "designer_answer") is not None
            check("B4b 轉統包:統包接手+設計師待回覆清空", to_contractor and dsn_cleared and con_holds, kind="SAFE",
                  detail=txt(r4b)[:26])

            # B5 健壯性:date_start=NULL 派工不崩
            anull = CrewAssignment(project_id=p1.id, crew_id=crew.id, crew_name=f"{TAG}水電班",
                                   category="水電", date_start=None, date_end=None)
            db.add(anull); await db.commit()
            try:
                sit = crew_handler._assignment_situation(anull, date.today())
                await crew_handler._reportable_assignments(db, crew.id, date.today())
                check("B5 date_start=NULL 派工 → 分類/可回報不崩", True, detail=f"situation={sit}")
            except Exception as e:
                check("B5 date_start=NULL 派工 → 分類/可回報不崩", False, kind="FINDING", detail=type(e).__name__)
            await db.delete(anull); await db.commit()

            # B6 延工(過 date_end 未 done)仍在可回報窗口
            aw = (await db.execute(select(CrewAssignment).where(
                CrewAssignment.crew_id == crew.id, CrewAssignment.project_id == p1.id))).scalars().first()
            aw.date_start = date.today() - timedelta(days=10); aw.date_end = date.today() - timedelta(days=3)
            aw.status = "in_progress"; await db.commit()
            reportable = await crew_handler._reportable_assignments(db, crew.id, date.today())
            check("B6 延工(過 date_end 未 done)仍可回報", any(p.id == p1.id for _, p in reportable), kind="SAFE",
                  detail="空間+時間閘門對延工放行")

            # B7 跨工班隔離
            PUSHED.clear()
            await crew_handler.handle_crew_image(db, await db.get(Crew, crewB.id), "mB", "")
            mud = (await db.execute(select(CrewReport).where(CrewReport.crew_id == crewB.id))).scalars().all()
            check("B7 泥作班回報只綁自己派工,不污染水電班",
                  len(mud) >= 1 and all(r.crew_id == crewB.id for r in mud), kind="SAFE",
                  detail=f"泥作報告數={len(mud)}")

        finally:
            await db.rollback(); await purge()
            print("\n🧹 已清除破壞測試資料")
    print("="*74); print(f"通過/處理正確: {sum(R)}/{len(R)}"); print("="*74)
    import sys as _sys; _sys.exit(0 if sum(R) == len(R) else 1)

asyncio.run(main())
