"""Phase A 工班通報流程的端對端驗證(自建假資料、停用真實 Line、跑完清掉)。

用法:PYTHONPATH=. uv run python scripts/test_crew_flow.py
"""
import asyncio
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.client import Client
from app.models.crew import BindingStatus, Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import CrewAssignment, Milestone, Project
from app.models.staff import StaffMember, StaffRole
from app.services import crew_handler, identity, verify_handler

# 停用真實 Line(push/reply 會被略過,不送任何訊息)
settings.line_channel_access_token = ""

CLIENT_LINE = "U_test_client_xyz"
STAFF_LINE = "U_test_staff_xyz"
CREW_LINE = "U_test_crew_xyz"

PASS, FAIL = "✅", "❌"
results = []
def check(name, cond):
    results.append(cond)
    print(f"  {PASS if cond else FAIL} {name}")


async def _wipe(db):
    """清掉測試資料,順序:reports(依 crew)→ project(連鎖)→ crew → staff → client。"""
    crew_ids = (
        await db.execute(select(Crew.id).where(Crew.line_user_id.in_([CREW_LINE, "U_newcrew_xyz"])))
    ).scalars().all()
    if crew_ids:
        await db.execute(delete(CrewReport).where(CrewReport.crew_id.in_(crew_ids)))
    cl = (await db.execute(select(Client).where(Client.line_user_id == CLIENT_LINE))).scalar_one_or_none()
    if cl:
        await db.execute(delete(Project).where(Project.client_id == cl.id))
        await db.execute(delete(Client).where(Client.id == cl.id))
    await db.execute(delete(Crew).where(Crew.line_user_id.in_([CREW_LINE, "U_newcrew_xyz"])))
    await db.execute(delete(StaffMember).where(StaffMember.line_user_id == STAFF_LINE))
    await db.commit()


async def main():
    async with AsyncSessionLocal() as db:
        await _wipe(db)  # 清理上次殘留

        # ---- 建測試資料 ----
        client = Client(name="測試業主A", line_user_id=CLIENT_LINE)
        db.add(client); await db.flush()
        project = Project(client_id=client.id, name="測試案-民生社區", address="台北市松山區民生東路")
        db.add(project); await db.flush()
        names = ["拆除工程", "水電配管", "泥作 / 砌磚", "木作 / 天花板"]
        for i, n in enumerate(names):
            db.add(Milestone(project_id=project.id, name=n, sort_order=i,
                             actual_date=date.today() if i < 2 else None))
        staff = StaffMember(name="陳統包", role=StaffRole.contractor, line_user_id=STAFF_LINE, active=True)
        crew = Crew(name="林師傅", category="泥作", line_user_id=CREW_LINE,
                    binding_status=BindingStatus.active, active=True)
        db.add_all([staff, crew]); await db.flush()
        db.add(CrewAssignment(project_id=project.id, crew_id=crew.id, crew_name="林師傅",
                              category="泥作", date_start=date.today(), date_end=date.today() + timedelta(days=3),
                              status="in_progress"))
        await db.commit()
        await db.refresh(crew); await db.refresh(staff); await db.refresh(project)

        print("\n[1] 身分解析")
        k1, _ = await identity.resolve_actor(db, CREW_LINE); check("crew 認得", k1 == "crew")
        k2, _ = await identity.resolve_actor(db, STAFF_LINE); check("staff 認得", k2 == "staff")
        k3, _ = await identity.resolve_actor(db, CLIENT_LINE); check("client 認得", k3 == "client")
        k4, _ = await identity.resolve_actor(db, "U_nobody"); check("unknown 認得", k4 == "unknown")

        print("\n[2] 查派工(今天)")
        msgs = await crew_handler.handle_crew_text(db, crew, "我今天去哪個案場")
        txt = msgs[0]["text"]
        check("回覆含案名", "測試案-民生社區" in txt)
        check("只回自己派工(不含他案)", "大安區自宅" not in txt)

        print("\n[3] 工班傳照片 → 待驗證(單一案場自動連結)")
        msgs = await crew_handler.handle_crew_image(db, crew, "msgid-1", "")
        check("回工班『送驗證中』", "驗證" in msgs[0]["text"])
        report = (await db.execute(
            select(CrewReport).where(CrewReport.crew_id == crew.id).order_by(CrewReport.created_at.desc())
        )).scalars().first()
        check("建立 CrewReport", report is not None)
        check("狀態 pending_review", report.status == CrewReportStatus.pending_review)
        guessed = await db.get(Milestone, report.milestone_id) if report.milestone_id else None
        check("猜到泥作里程碑", guessed is not None and "泥作" in guessed.name)

        print("\n[4] 驗證前:業主可見里程碑未變")
        check("泥作里程碑仍未完成", guessed.actual_date is None)
        check("泥作里程碑尚無照片", len(guessed.photos) == 0)

        print("\n[5] 統包通過並標記完成 → 上架")
        msgs = await verify_handler.handle_verify_postback(db, staff, "approve_complete", str(report.id))
        check("回覆已通過", "通過" in msgs[0]["text"])
        await db.refresh(report); await db.refresh(guessed)
        check("report=approved", report.status == CrewReportStatus.approved)
        check("reviewer 記錄", report.reviewed_by_staff_id == staff.id)
        check("照片上架到里程碑", len(guessed.photos) == 1)
        check("標記完成(設 actual_date)", guessed.actual_date == date.today())

        print("\n[6] 重複驗證被擋")
        msgs = await verify_handler.handle_verify_postback(db, staff, "approve", str(report.id))
        check("已處理過提示", "處理過" in msgs[0]["text"])

        # 原派工已被 approve_complete 設為 done；為讓 [7] 退回流程有一筆可回報的派工，
        # 在此插入第二個案場(同業主)及一筆進行中派工。
        p2 = Project(client_id=client.id, name="測試案-第二現場", address="台北市中山區")
        db.add(p2); await db.flush()
        db.add(Milestone(project_id=p2.id, name="泥作 / 砌磚", sort_order=0))
        db.add(CrewAssignment(
            project_id=p2.id, crew_id=crew.id, crew_name="林師傅",
            category="泥作", date_start=date.today(), date_end=date.today() + timedelta(days=3),
            status="in_progress",
        ))
        await db.commit()

        print("\n[7] 退回流程 + 原因轉達")
        msgs = await crew_handler.handle_crew_image(db, crew, "msgid-2", "")
        report2 = (await db.execute(
            select(CrewReport).where(CrewReport.crew_id == crew.id, CrewReport.status == CrewReportStatus.pending_review)
        )).scalars().first()
        check("第二筆 pending", report2 is not None)
        await verify_handler.handle_verify_postback(db, staff, "reject", str(report2.id))
        await db.refresh(report2)
        check("狀態 rejected", report2.status == CrewReportStatus.rejected)
        msgs = await verify_handler.handle_staff_reject_reason(db, staff, "防水沒做滿,請補做")
        await db.refresh(report2)
        check("退回原因落庫", report2.reject_reason == "防水沒做滿,請補做")
        check("回覆已轉達", msgs is not None and "轉達" in msgs[0]["text"])

        print("\n[8] 綁定流程")
        msgs = await crew_handler.staff_create_crew(db, "新增工班 王水電 水電")
        check("產生綁定碼", "綁定碼" in msgs[0]["text"])
        code = msgs[0]["text"].split("綁定碼:")[1].split("\n")[0].strip()
        msgs = await crew_handler.try_bind(db, "U_newcrew_xyz", code)
        check("綁定成功", "綁定成功" in msgs[0]["text"])
        newk, _ = await identity.resolve_actor(db, "U_newcrew_xyz")
        check("新工班可被認得", newk == "crew")

        # ---- 清理 ----
        await _wipe(db)

        print(f"\n=== {sum(results)}/{len(results)} 通過 ===")
        print("CLEANED" if all(results) else "SOME FAILED")


if __name__ == "__main__":
    asyncio.run(main())
