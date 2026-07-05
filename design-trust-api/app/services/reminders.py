"""自動提醒引擎(E)。

每日掃描三類事項並主動推 Line:
1. 逾期里程碑 → 推該案的設計師/統包(ProjectStaff)
2. 工班撞期 → 推統包
3. 隔天派工 → 推當天有工的工班

未綁 Line 者只計入預覽、不實送(demo 友善)。設計上「不直接推業主」,
業主進度只走驗證通過路徑(crew↔owner 隔離)。
"""
import logging
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crew import Crew
from app.models.project import CrewAssignment, Milestone, Project
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.services import dashboard, line_push
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

logger = logging.getLogger("reminders")


def _md(d: date) -> str:
    return f"{d.month}/{d.day}"


async def _project_staff_lines(db: AsyncSession, project_id) -> list[StaffMember]:
    rows = (
        await db.execute(
            select(StaffMember)
            .join(ProjectStaff, ProjectStaff.staff_id == StaffMember.id)
            .where(
                ProjectStaff.project_id == project_id,
                StaffMember.active.is_(True),
                StaffMember.line_user_id.isnot(None),
            )
        )
    ).scalars().all()
    return rows


async def _contractor_lines(db: AsyncSession) -> list[StaffMember]:
    rows = (
        await db.execute(
            select(StaffMember).where(
                StaffMember.active.is_(True), StaffMember.line_user_id.isnot(None)
            )
        )
    ).scalars().all()
    return [s for s in rows if s.role == StaffRole.contractor] or rows


async def build_reminders(db: AsyncSession, today: date | None = None) -> list[dict]:
    """回傳要送的提醒清單(預覽用):[{kind, to_name, to_line, text}]。"""
    today = today or date.today()
    tomorrow = today + timedelta(days=1)
    out: list[dict] = []

    # 1. 逾期里程碑(per 案)
    projects = (await db.execute(select(Project))).scalars().all()
    for p in projects:
        ms = (
            await db.execute(
                select(Milestone).where(
                    Milestone.project_id == p.id,
                    Milestone.actual_date.is_(None),
                    Milestone.planned_date.isnot(None),
                    Milestone.planned_date < today,
                )
            )
        ).scalars().all()
        if not ms:
            continue
        items = "、".join(f"{m.name}(逾{(today - m.planned_date).days}天)" for m in ms)
        text = f"⚠ {p.name} 逾期提醒:{items}。請儘快處理或更新排程。"
        targets = await _project_staff_lines(db, p.id)
        if targets:
            for s in targets:
                out.append({"kind": "overdue", "to_name": s.name, "to_line": s.line_user_id, "text": text})
        else:
            out.append({"kind": "overdue", "to_name": "(無綁定人員)", "to_line": None, "text": text})

    # 2. 工班撞期 → 統包
    conflicts = await dashboard.find_conflicts(db)
    if conflicts:
        lines = ["⚠ 工班撞期提醒,請調整排程:"]
        for c in conflicts:
            ps = " / ".join(a["project_name"] for a in c["assignments"])
            lines.append(f"• {c['crew_name']} {c['overlap_start']}~{c['overlap_end']}:{ps}")
        text = "\n".join(lines)
        targets = await _contractor_lines(db)
        if targets:
            for s in targets:
                out.append({"kind": "conflict", "to_name": s.name, "to_line": s.line_user_id, "text": text})
        else:
            out.append({"kind": "conflict", "to_name": "(無綁定統包)", "to_line": None, "text": text})

    # 3. 隔天派工 → 工班
    assigns = (
        await db.execute(
            select(CrewAssignment).where(
                CrewAssignment.crew_id.isnot(None),
                CrewAssignment.date_start <= tomorrow,
                CrewAssignment.date_end >= tomorrow,
            )
        )
    ).scalars().all()
    by_crew: dict = {}
    for a in assigns:
        by_crew.setdefault(a.crew_id, []).append(a)
    for crew_id, items in by_crew.items():
        crew = await db.get(Crew, crew_id)
        if not crew:
            continue
        parts = []
        for a in items:
            proj = await db.get(Project, a.project_id)
            pname = proj.name if proj else "案場"
            parts.append(f"{pname} 的 {a.category or '工程'}({_md(a.date_start)}~{_md(a.date_end)})")
        warn = "(⚠ 同日多場,請確認)" if len(items) > 1 else ""
        text = f"📌 明天({_md(tomorrow)})派工:" + "、".join(parts) + warn
        out.append({"kind": "dispatch", "to_name": crew.name, "to_line": crew.line_user_id, "text": text})

    return out


_KIND_DISPATCH: dict[str, tuple[Role, MessageType]] = {
    "overdue":  (Role.contractor, MessageType.reminder),
    "conflict": (Role.contractor, MessageType.schedule_conflict),
    "dispatch": (Role.crew,       MessageType.reminder),
}


async def send_reminders(db: AsyncSession, today: date | None = None) -> dict:
    """送出提醒(有綁 Line 才實送),回傳統計與預覽。"""
    items = await build_reminders(db, today)
    sent = 0
    for it in items:
        if it["to_line"]:
            recipient, msg_type = _KIND_DISPATCH[it["kind"]]
            await dispatch(Role.system, recipient, msg_type, [line_push.text_msg(it["text"])], to=it["to_line"])
            sent += 1
    by_kind = {k: sum(1 for i in items if i["kind"] == k) for k in ("overdue", "conflict", "dispatch")}
    logger.info("[REMINDERS] total=%d sent=%d kinds=%s", len(items), sent, by_kind)
    return {"total": len(items), "sent": sent, "by_kind": by_kind, "preview": items}
