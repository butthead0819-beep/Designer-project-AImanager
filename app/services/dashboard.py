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


async def conflict_map(db: AsyncSession) -> dict:
    """回 {assignment_id: [{with_project, overlap_start, overlap_end}, ...]}(同工班日期重疊)。"""
    rows = (
        await db.execute(
            select(CrewAssignment, Project.name)
            .join(Project, CrewAssignment.project_id == Project.id)
            .where(CrewAssignment.crew_id.isnot(None))
        )
    ).all()
    by_crew: dict = defaultdict(list)
    for a, pname in rows:
        by_crew[a.crew_id].append((a, pname))
    m: dict = defaultdict(list)
    for items in by_crew.values():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                (a, pa), (b, pb) = items[i], items[j]
                if not (a.date_start and a.date_end and b.date_start and b.date_end):
                    continue
                if a.date_start <= b.date_end and b.date_start <= a.date_end:
                    os_, oe = max(a.date_start, b.date_start), min(a.date_end, b.date_end)
                    m[a.id].append({"with_project": pb, "overlap_start": os_, "overlap_end": oe})
                    m[b.id].append({"with_project": pa, "overlap_start": os_, "overlap_end": oe})
    return m


async def build_gantt(db: AsyncSession) -> dict:
    """跨案甘特圖資料:每案工班排程長條 + 里程碑標記。"""
    today = date.today()
    cmap = await conflict_map(db)
    projects = (
        await db.execute(
            select(Project).where(Project.status != ProjectStatus.completed).order_by(Project.created_at)
        )
    ).scalars().all()

    dates: list[date] = [today]
    out: list[dict] = []
    for p in projects:
        if p.start_date:
            dates.append(p.start_date)
        if p.expected_end:
            dates.append(p.expected_end)
        staff_rows = (
            await db.execute(
                select(ProjectStaff, StaffMember)
                .join(StaffMember, ProjectStaff.staff_id == StaffMember.id)
                .where(ProjectStaff.project_id == p.id)
            )
        ).all()
        designer = next((s.name for ps, s in staff_rows if ps.role == StaffRole.designer), None)
        contractor = next((s.name for ps, s in staff_rows if ps.role == StaffRole.contractor), None)
        assigns = (
            await db.execute(
                select(CrewAssignment).where(CrewAssignment.project_id == p.id).order_by(CrewAssignment.date_start)
            )
        ).scalars().all()
        bars = []
        for a in assigns:
            if not (a.date_start and a.date_end):
                continue
            dates.extend([a.date_start, a.date_end])
            cw = cmap.get(a.id, [])
            bars.append({
                "crew_name": a.crew_name, "category": a.category,
                "date_start": a.date_start, "date_end": a.date_end,
                "status": a.status, "conflict": bool(cw), "conflict_with": cw,
            })
        ms = (
            await db.execute(
                select(Milestone).where(Milestone.project_id == p.id).order_by(Milestone.sort_order)
            )
        ).scalars().all()
        markers = []
        for m in ms:
            if m.planned_date:
                dates.append(m.planned_date)
                markers.append({"name": m.name, "planned_date": m.planned_date, "done": m.actual_date is not None})
        out.append({
            "id": str(p.id), "name": p.name, "status": p.status.value,
            "start_date": p.start_date, "expected_end": p.expected_end,
            "designer": designer, "contractor": contractor,
            "bars": bars, "milestones": markers,
        })

    start = min(dates) if dates else today
    end = max(dates) if dates else today
    return {"start": start, "end": end, "today": today, "projects": out}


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
