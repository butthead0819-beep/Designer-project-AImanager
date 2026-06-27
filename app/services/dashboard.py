"""多案件營運 dashboard 彙總 + 工班撞期衝突偵測。"""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crew import Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import CrewAssignment, Milestone, Project, ProjectStatus
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole


async def find_conflicts(db: AsyncSession) -> list[dict]:
    """同一工班日期區間重疊的派工(跨案撞期)。"""
    rows = (
        await db.execute(
            select(CrewAssignment, Project.name.label("pname"), Crew.name.label("cname"))
            .join(Project, CrewAssignment.project_id == Project.id)
            .join(Crew, CrewAssignment.crew_id == Crew.id)
        )
    ).all()
    by_crew: dict = defaultdict(list)
    for a, pname, cname in rows:
        by_crew[(a.crew_id, cname)].append((a, pname))

    conflicts: list[dict] = []
    for (cid, cname), items in by_crew.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, pa = items[i]
                b, pb = items[j]
                if not (a.date_start and a.date_end and b.date_start and b.date_end):
                    continue
                if a.date_start <= b.date_end and b.date_start <= a.date_end:  # 區間重疊
                    conflicts.append({
                        "crew_id": str(cid),
                        "crew_name": cname,
                        "overlap_start": max(a.date_start, b.date_start),
                        "overlap_end": min(a.date_end, b.date_end),
                        "assignments": [
                            {"project_name": pa, "category": a.category,
                             "date_start": a.date_start, "date_end": a.date_end, "status": a.status},
                            {"project_name": pb, "category": b.category,
                             "date_start": b.date_start, "date_end": b.date_end, "status": b.status},
                        ],
                    })
    return conflicts


async def build_dashboard(db: AsyncSession) -> dict:
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)

    projects = (await db.execute(select(Project).order_by(Project.created_at))).scalars().all()
    summary = {"active": 0, "overdue_projects": 0, "pending_reports": 0, "conflicts": 0}
    out: list[dict] = []

    for p in projects:
        ms = (
            await db.execute(
                select(Milestone).where(Milestone.project_id == p.id).order_by(Milestone.sort_order)
            )
        ).scalars().all()
        total = len(ms)
        done = sum(1 for m in ms if m.actual_date)
        pending = [m for m in ms if not m.actual_date]
        next_m = next((m for m in pending if m.planned_date), pending[0] if pending else None)
        overdue = [
            {"name": m.name, "planned_date": m.planned_date, "days_overdue": (today - m.planned_date).days}
            for m in pending if m.planned_date and m.planned_date < today
        ]

        staff_rows = (
            await db.execute(
                select(ProjectStaff, StaffMember)
                .join(StaffMember, ProjectStaff.staff_id == StaffMember.id)
                .where(ProjectStaff.project_id == p.id)
            )
        ).all()
        designer = next((s.name for ps, s in staff_rows if ps.role == StaffRole.designer), None)
        contractor = next((s.name for ps, s in staff_rows if ps.role == StaffRole.contractor), None)

        crews = (
            await db.execute(
                select(CrewAssignment).where(
                    CrewAssignment.project_id == p.id,
                    CrewAssignment.date_start <= week_end,
                    CrewAssignment.date_end >= week_start,
                ).order_by(CrewAssignment.date_start)
            )
        ).scalars().all()

        pending_reports = (
            await db.execute(
                select(func.count()).select_from(CrewReport).where(
                    CrewReport.project_id == p.id,
                    CrewReport.status == CrewReportStatus.pending_review,
                )
            )
        ).scalar() or 0

        if p.status == ProjectStatus.active:
            summary["active"] += 1
        if overdue:
            summary["overdue_projects"] += 1
        summary["pending_reports"] += pending_reports

        out.append({
            "id": str(p.id),
            "name": p.name,
            "status": p.status.value,
            "expected_end": p.expected_end,
            "actual_end": p.actual_end,
            "designer": designer,
            "contractor": contractor,
            "progress": {"done": done, "total": total, "pct": round(done * 100 / total) if total else 0},
            "next_milestone": (
                {"name": next_m.name, "planned_date": next_m.planned_date} if next_m else None
            ),
            "overdue": overdue,
            "this_week_crews": [
                {"crew_name": c.crew_name, "category": c.category,
                 "date_start": c.date_start, "date_end": c.date_end, "status": c.status}
                for c in crews
            ],
            "pending_reports": pending_reports,
        })

    conflicts = await find_conflicts(db)
    summary["conflicts"] = len(conflicts)
    return {"summary": summary, "projects": out, "conflicts": conflicts}
