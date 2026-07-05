"""補 dashboard demo 資料:指派設計師/統包、加第二個案場(含逾期)、製造一筆工班撞期。

用法:PYTHONPATH=. uv run python scripts/seed_dashboard_demo.py(可重複執行)
"""
import asyncio
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.database import AsyncSessionLocal
from app.models.client import Client
from app.models.crew import BindingStatus, Crew
from app.models.project import CrewAssignment, Milestone, Project, ProjectStatus
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole

CREW_NAME = "阿明水電班(demo)"
P2_NAME = "信義路 二房翻新(demo)"
C2_LINE = "U_dashboard_demo_client2"


async def get_or_create_staff(db, name, role):
    s = (await db.execute(select(StaffMember).where(StaffMember.name == name))).scalar_one_or_none()
    if not s:
        s = StaffMember(name=name, role=role, active=True)
        db.add(s); await db.flush()
    return s


async def assign(db, project_id, staff_id, role):
    exists = (await db.execute(select(ProjectStaff).where(
        ProjectStaff.project_id == project_id, ProjectStaff.staff_id == staff_id,
        ProjectStaff.role == role))).scalar_one_or_none()
    if not exists:
        db.add(ProjectStaff(project_id=project_id, staff_id=staff_id, role=role))


async def main():
    async with AsyncSessionLocal() as db:
        today = date.today()

        designer = await get_or_create_staff(db, "王設計", StaffRole.designer)
        contractor = await get_or_create_staff(db, "陳統包", StaffRole.contractor)
        await db.flush()

        # 主案:大安區自宅(既有)
        p1 = (await db.execute(select(Project).where(Project.name.like("大安區自宅%")))).scalars().first()
        if p1:
            await assign(db, p1.id, designer.id, StaffRole.designer)
            await assign(db, p1.id, contractor.id, StaffRole.contractor)

        # 第二案(含一個逾期里程碑)
        c2 = (await db.execute(select(Client).where(Client.line_user_id == C2_LINE))).scalar_one_or_none()
        if not c2:
            c2 = Client(name="李小姐(demo)", line_user_id=C2_LINE)
            db.add(c2); await db.flush()
        await db.execute(delete(Project).where(Project.name == P2_NAME))
        p2 = Project(client_id=c2.id, name=P2_NAME, address="台北市大安區信義路三段",
                     area_sqm=22, budget_total=1_600_000, status=ProjectStatus.active,
                     start_date=today - timedelta(days=20), expected_end=today + timedelta(days=40))
        db.add(p2); await db.flush()
        stages = [
            ("拆除工程", today - timedelta(days=18), today - timedelta(days=15)),  # done
            ("水電配管", today - timedelta(days=5), None),                          # 逾期!(預計過了未完成)
            ("泥作 / 砌磚", today + timedelta(days=5), None),
            ("木作 / 天花板", today + timedelta(days=20), None),
        ]
        for i, (n, planned, actual) in enumerate(stages):
            db.add(Milestone(project_id=p2.id, name=n, sort_order=i, planned_date=planned, actual_date=actual))
        await assign(db, p2.id, designer.id, StaffRole.designer)
        await assign(db, p2.id, contractor.id, StaffRole.contractor)

        # 撞期工班:同一 Crew 排在兩案重疊日期
        await db.execute(delete(CrewAssignment).where(CrewAssignment.crew_name == CREW_NAME))
        crew = (await db.execute(select(Crew).where(Crew.name == CREW_NAME))).scalar_one_or_none()
        if not crew:
            crew = Crew(name=CREW_NAME, category="水電", binding_status=BindingStatus.unbound, active=True)
            db.add(crew); await db.flush()
        span_a = (today + timedelta(days=2), today + timedelta(days=6))
        span_b = (today + timedelta(days=4), today + timedelta(days=8))  # 與 A 重疊 4~6
        if p1:
            db.add(CrewAssignment(project_id=p1.id, crew_id=crew.id, crew_name=CREW_NAME,
                                  category="水電", date_start=span_a[0], date_end=span_a[1], status="scheduled"))
        db.add(CrewAssignment(project_id=p2.id, crew_id=crew.id, crew_name=CREW_NAME,
                              category="水電", date_start=span_b[0], date_end=span_b[1], status="scheduled"))

        await db.commit()
        print(f"✅ 指派 王設計/陳統包;新增 {P2_NAME}(含逾期水電);{CREW_NAME} 在兩案 {span_a[0]}~{span_a[1]} / {span_b[0]}~{span_b[1]} 撞期")


if __name__ == "__main__":
    asyncio.run(main())
