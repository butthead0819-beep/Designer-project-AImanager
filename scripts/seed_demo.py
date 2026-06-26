"""塞一個完整的 demo 案場（綁定 demo 業主的 Line userId），各類資料齊全。

用法：uv run python scripts/seed_demo.py
會清掉該 Line 帳號既有案場後重建，可重複執行。
"""
import asyncio
from datetime import date, datetime, timezone

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.client import Client
from app.models.cost import ChangeOrder, ChangeOrderStatus, CostItem, Payment
from app.models.design_issue import DesignIssue, DesignIssueStatus
from app.models.feedback import WarrantyRequest, WarrantyStatus
from app.models.material import Material
from app.models.project import CrewAssignment, Milestone, Project, ProjectStatus

LINE_USER_ID = "Ua23929319899463e52b84d9be7b29aa1"


def d(s: str) -> date:
    return date.fromisoformat(s)


async def main() -> None:
    async with AsyncSessionLocal() as db:
        # 1) 業主（綁 Line）
        client = (
            await db.execute(select(Client).where(Client.line_user_id == LINE_USER_ID))
        ).scalar_one_or_none()
        if client:
            await db.execute(delete(Project).where(Project.client_id == client.id))  # DB 連鎖刪子表
            client.name = "黃先生（測試業主）"
        else:
            client = Client(name="黃先生（測試業主）", line_user_id=LINE_USER_ID)
            db.add(client)
        await db.flush()

        # 2) 案場
        project = Project(
            client_id=client.id,
            name="大安區自宅 35坪老屋翻新",
            address="台北市大安區復興南路一段",
            area_sqm=35,
            budget_total=2_800_000,
            budget_committed=49_500,  # 已核可追加（28000+3500+18000）
            start_date=d("2026-05-01"),
            expected_end=d("2026-08-15"),
            status=ProjectStatus.active,
        )
        db.add(project)
        await db.flush()
        pid = project.id

        # 3) 里程碑（前 3 完成、其餘待處理；含現場狀況/待辦備註）
        milestones = [
            ("設計定案 + 合約簽署", d("2026-04-20"), d("2026-04-28"), "平面與立面定案，簽約金已收。"),
            ("拆除工程", d("2026-05-05"), d("2026-05-10"), "拆除完成。發現主浴牆面壁癌，已開變更單追加防水。"),
            ("水電配管", d("2026-05-12"), d("2026-05-25"), "全室重配電、新增廚房專迴。待處理：主臥網路出線位置待業主確認。"),
            ("泥作 / 砌磚", d("2026-06-26"), None, "防水施作中。磁磚交期延後，泥作進場順延 3 天。"),
            ("木作 / 天花板", d("2026-07-08"), None, "待泥作完成後進場。"),
            ("油漆 / 磁磚", d("2026-07-22"), None, None),
            ("系統傢具安裝", d("2026-08-01"), None, None),
            ("燈具 / 衛浴設備", d("2026-08-08"), None, None),
            ("驗收 + 交屋", d("2026-08-15"), None, "觸發驗收清單。"),
        ]
        for i, (name, planned, actual, notes) in enumerate(milestones):
            db.add(Milestone(
                project_id=pid, name=name, sort_order=i,
                planned_date=planned, actual_date=actual, notes=notes,
            ))

        # 4) 建材（品牌/型號/色號/報價/供應商/工廠交期/安裝狀態）
        materials = [
            ("地板", "富銘", "超耐磨木地板 EGGER H1001", "淺橡木", "富銘地板", 2800, 35, "2026-07-10", "pending"),
            ("牆磚", "冠軍磁磚", "石紋瓷板 60x120", "雪花白", "冠軍建材", 1800, 60, "2026-06-28", "pending"),
            ("油漆", "得利 Dulux", "竹炭健康居", "米白 00YY 83/029", "得利專賣店", 1200, 8, "2026-07-20", "pending"),
            ("系統櫃", "Egger", "E1V313 防潮塑合板", "白橡", "歐德系統傢具", 180000, 1, "2026-07-25", "pending"),
            ("廚具", "櫻花", "石英石檯面 + 下櫃", "曜石黑", "櫻花廚衛", 150000, 1, "2026-07-22", "pending"),
            ("衛浴設備", "TOTO", "CW923 單體馬桶", "白", "和成代理", 12000, 2, "2026-08-01", "pending"),
            ("燈具", "Philips", "LED 崁燈 9W", "自然光 4000K", "全國電子", 450, 30, "2026-08-03", "pending"),
        ]
        for cat, brand, model, color, sup, price, qty, deliv, inst in materials:
            db.add(Material(
                project_id=pid, category=cat, brand=brand, model=model, color_code=color,
                supplier=sup, unit_price=price, qty=qty,
                expected_delivery=d(deliv), install_status=inst,
            ))

        # 5) 成本明細
        costs = [
            ("設計費", 200000, 200000),
            ("拆除工程", 120000, 135000),
            ("水電工程", 280000, 290000),
            ("泥作工程", 220000, None),
            ("木作工程", 350000, None),
            ("油漆工程", 90000, None),
            ("系統櫃", 180000, None),
            ("廚具", 150000, None),
            ("衛浴設備", 130000, None),
            ("燈具", 60000, None),
        ]
        for name, est, act in costs:
            db.add(CostItem(project_id=pid, name=name, estimated_amount=est, actual_amount=act))

        # 6) 變更單
        db.add(ChangeOrder(project_id=pid, title="主浴牆面壁癌防水追加", amount=28000,
                           reason="拆除後發現壁癌，需重做防水", status=ChangeOrderStatus.executed))
        db.add(ChangeOrder(project_id=pid, title="玄關鞋櫃加大", amount=18000,
                           reason="業主要求增加收納量", status=ChangeOrderStatus.approved))
        db.add(ChangeOrder(project_id=pid, title="主臥床頭增加插座", amount=3500,
                           reason="業主要求床頭兩側各加一組插座", status=ChangeOrderStatus.pending_client))

        # 7) 付款
        db.add(Payment(project_id=pid, phase="簽約金（頭期）", amount=560000, paid_date=d("2026-04-28")))
        db.add(Payment(project_id=pid, phase="第二期（拆除/水電完成）", amount=700000, paid_date=d("2026-05-26")))
        db.add(Payment(project_id=pid, phase="第三期（泥作/木作）", amount=700000, paid_date=None))
        db.add(Payment(project_id=pid, phase="尾款（驗收交屋）", amount=840000, paid_date=None))

        # 8) 工班排程（含進度狀態）
        crews = [
            ("王記拆除", "拆除", "2026-05-05", "2026-05-10", "done", "如期完成"),
            ("陳師傅水電", "水電", "2026-05-12", "2026-05-25", "done", "新增廚房專迴"),
            ("林師傅泥作", "泥作", "2026-06-26", "2026-07-05", "in_progress", "浴室防水施作中"),
            ("黃師傅木作", "木作", "2026-07-08", "2026-07-18", "scheduled", "待泥作完成"),
            ("立邦油漆", "油漆", "2026-07-22", "2026-07-28", "scheduled", None),
        ]
        for name, cat, ds, de, st, notes in crews:
            db.add(CrewAssignment(
                project_id=pid, crew_name=name, category=cat,
                date_start=d(ds), date_end=d(de), status=st, notes=notes,
            ))

        # 9) 設計問題 / RFI（統包↔設計師）
        db.add(DesignIssue(
            project_id=pid, title="主臥更衣室吊桿高度", category="木作", raised_by="統包",
            detail="圖面標吊衣桿 180cm，業主身高 158，是否調整？",
            answer="調整為 165cm 吊桿，上方加一層收納層板。", status=DesignIssueStatus.answered,
        ))
        db.add(DesignIssue(
            project_id=pid, title="客廳電視牆出線位置", category="水電", raised_by="統包",
            detail="預埋管線位置與沙發配置衝突。",
            answer="出線改至電視牆左側 30cm。", status=DesignIssueStatus.answered,
        ))
        db.add(DesignIssue(
            project_id=pid, title="浴室乾濕分離洩水坡度", category="泥作", raised_by="工班",
            detail="地坪洩水方向需確認，落水頭位置圖面不清。",
            answer=None, status=DesignIssueStatus.open,
        ))

        # 10) 保固 / 報修
        due = datetime(2026, 6, 27, 18, 0, tzinfo=timezone.utc)
        db.add(WarrantyRequest(
            project_id=pid, description="廚房龍頭出水量偏小", status=WarrantyStatus.assigned,
            assigned_worker="陳師傅水電", due_at=due,
        ))
        db.add(WarrantyRequest(
            project_id=pid, description="客廳地板靠窗處踩踏有異音", status=WarrantyStatus.submitted,
        ))

        await db.commit()
        print(f"✅ seeded project {pid} for client {client.id} (line={LINE_USER_ID})")


if __name__ == "__main__":
    asyncio.run(main())
