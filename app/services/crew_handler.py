"""工班分支:綁定、查派工、圖片回報、判案場、猜階段、推播統包/設計師。

設計原則:此模組的任何路徑都【不得】推播業主或讀業主/成本資料。
業主端更新只由 verify_handler 的「通過」路徑發出。
"""
import io
import logging
import re
import secrets
import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.crew import BindingStatus, Crew
from app.models.crew_report import CrewReport, CrewReportStatus
from app.models.project import CrewAssignment, Milestone, Project
from app.models.project_staff import ProjectStaff
from app.models.staff import StaffMember, StaffRole
from app.repositories.pending_comms import count_pending, peek_pending, pop_pending, set_pending
from app.services import line_push, llm_client, onboarding, owner_binding, r2_client
from app.services.comms_dispatch import dispatch
from app.services.comms_policy import MessageType, Role

_ETC_RE = re.compile(r"\D*(\d{1,2})\D*")

logger = logging.getLogger("crew_handler")

_PLACEHOLDER = "https://placehold.co/640x480/ddd/555?text=Pending+Review"
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/heic": "heic", "image/webp": "webp"}


async def _store_line_image(message_id: str) -> str:
    """抓 Line 圖片 → 上傳 R2 → 回真實 URL。R2 未設定或抓取失敗時回佔位圖。"""
    if not (settings.r2_public_url and settings.r2_access_key_id):
        return _PLACEHOLDER
    fetched = await line_push.fetch_message_content(message_id)
    if not fetched:
        return _PLACEHOLDER
    data, content_type = fetched
    ext = _EXT.get(content_type.split(";")[0].strip(), "jpg")
    key = f"crew-reports/{date.today().isoformat()}/{uuid.uuid4()}.{ext}"
    try:
        return await r2_client.upload_fileobj(io.BytesIO(data), key, content_type=content_type)
    except Exception:  # noqa: BLE001 — 上傳失敗不可中斷回報流程
        logger.exception("R2 upload failed for line message %s", message_id)
        return _PLACEHOLDER


# ---------- 綁定 ----------
async def try_bind(db: AsyncSession, line_user_id: str, text: str) -> list[dict]:
    """unknown 使用者輸入綁定碼 → 綁到對應的 pending Crew。"""
    code = text.strip().upper()
    crew = (
        await db.execute(
            select(Crew).where(
                Crew.binding_code == code, Crew.binding_status == BindingStatus.pending
            )
        )
    ).scalar_one_or_none()
    if not crew:
        owner_reply = await owner_binding.try_owner_bind(db, line_user_id, code)
        if owner_reply is not None:
            return owner_reply
        return [line_push.text_msg("請向統包索取綁定碼後輸入(例如 ABC123),或確認您的帳號已登記。")]
    crew.line_user_id = line_user_id
    crew.binding_status = BindingStatus.active
    crew.binding_code = None
    await db.commit()
    return [line_push.text_msg(
        f"綁定成功,{crew.name}!\n\n" + onboarding.CREW_GUIDE
    )]


# ---------- 查派工 ----------
def _which_day(text: str) -> tuple[date, str]:
    if "明天" in text or "明日" in text:
        return date.today() + timedelta(days=1), "明天"
    return date.today(), "今天"


async def _assignments_on(db: AsyncSession, crew_id, day: date) -> list[tuple[CrewAssignment, Project]]:
    rows = (
        await db.execute(
            select(CrewAssignment, Project)
            .join(Project, CrewAssignment.project_id == Project.id)
            .where(
                CrewAssignment.crew_id == crew_id,
                CrewAssignment.date_start <= day,
                CrewAssignment.date_end >= day,
            )
            .order_by(CrewAssignment.date_start)
        )
    ).all()
    return [(a, p) for a, p in rows]


async def _reportable_assignments(db: AsyncSession, crew_id, today: date) -> list[tuple[CrewAssignment, Project]]:
    """Open-window today: date_start null or <=today AND status != 'done'."""
    rows = (
        await db.execute(
            select(CrewAssignment, Project)
            .join(Project, CrewAssignment.project_id == Project.id)
            .where(
                CrewAssignment.crew_id == crew_id,
                CrewAssignment.status != "done",
                (CrewAssignment.date_start.is_(None)) | (CrewAssignment.date_start <= today),
            )
            .order_by(CrewAssignment.date_start)
        )
    ).all()
    return [(a, p) for a, p in rows]


async def _crew_all_assignments(db: AsyncSession, crew_id) -> list[tuple[CrewAssignment, Project]]:
    """All assignments for crew (any window/status) for message selection."""
    rows = (
        await db.execute(
            select(CrewAssignment, Project)
            .join(Project, CrewAssignment.project_id == Project.id)
            .where(CrewAssignment.crew_id == crew_id)
            .order_by(CrewAssignment.date_start)
        )
    ).all()
    return [(a, p) for a, p in rows]


def _assignment_situation(assignment: CrewAssignment, today: date) -> str:
    """Classify why an assignment is not reportable: 'done' | 'not_started' | 'open'."""
    if assignment.status == "done":
        return "done"
    if assignment.date_start is not None and assignment.date_start > today:
        return "not_started"
    return "open"


async def _match_assignment(db: AsyncSession, crew_id, project_id, day: date) -> CrewAssignment | None:
    """Mirror verify_handler._count_work_day matching for the ETC ask."""
    rows = (
        await db.execute(
            select(CrewAssignment).where(
                CrewAssignment.project_id == project_id,
                CrewAssignment.crew_id == crew_id,
            )
        )
    ).scalars().all()
    if not rows:
        return None
    for a in rows:
        if a.date_start and a.date_end and a.date_start <= day <= a.date_end:
            return a
    not_done = [a for a in rows if a.status != "done"]
    if len(not_done) == 1:
        return not_done[0]
    return None


async def _warn_downstream_conflict(db: AsyncSession, assignment: CrewAssignment, remaining_days: int) -> None:
    """Push schedule_conflict to project contractors when ETC finish collides with next trade start.

    Defensive: all failures are swallowed so the crew reply is never affected.
    """
    try:
        if not remaining_days or remaining_days <= 0:
            return
        # Reload after commit so non-PK attributes are not expired.
        fresh = await db.get(CrewAssignment, assignment.id)
        if fresh is None:
            return
        today = date.today()
        projected_finish = today + timedelta(days=remaining_days)
        nxt = (await db.execute(
            select(CrewAssignment)
            .where(
                CrewAssignment.project_id == fresh.project_id,
                CrewAssignment.id != fresh.id,
                CrewAssignment.date_start.is_not(None),
                CrewAssignment.date_start >= today,
                CrewAssignment.status != "done",
            )
            .order_by(CrewAssignment.date_start)
            .limit(1)
        )).scalar_one_or_none()
        if nxt is None or nxt.date_start is None:
            return
        if projected_finish <= nxt.date_start:
            return
        scoped = (await db.execute(
            select(StaffMember)
            .join(ProjectStaff, ProjectStaff.staff_id == StaffMember.id)
            .where(
                ProjectStaff.project_id == fresh.project_id,
                StaffMember.role == StaffRole.contractor,
                StaffMember.active.is_(True),
                StaffMember.line_user_id.is_not(None),
            )
            .distinct()
        )).scalars().all()
        if scoped:
            recipients = scoped
        else:
            recipients = (await db.execute(
                select(StaffMember).where(
                    StaffMember.role == StaffRole.contractor,
                    StaffMember.active.is_(True),
                    StaffMember.line_user_id.is_not(None),
                )
            )).scalars().all()
        if not recipients:
            return
        cur = fresh.category or fresh.crew_name or "工班"
        nxt_name = nxt.category or nxt.crew_name or "下一工班"
        gap_days = (nxt.date_start - today).days
        finish_mmdd = projected_finish.strftime("%m/%d")
        start_mmdd = nxt.date_start.strftime("%m/%d")
        msg = (
            f"⚠ 排程提醒:「{cur}」班回報還要 {remaining_days} 天"
            f"(預計 {finish_mmdd} 完成),但「{nxt_name}」預計 {start_mmdd} 進場"
            f"({gap_days} 天後),可能撞期,請協調。"
        )
        for s in recipients:
            await dispatch(
                Role.system, Role.contractor, MessageType.schedule_conflict,
                [line_push.text_msg(msg)], to=s.line_user_id,
            )
    except Exception:
        logger.exception("_warn_downstream_conflict failed for assignment %s", getattr(assignment, "id", None))


async def _etc_label(db: AsyncSession, assignment: CrewAssignment | None) -> str:
    """「【案名】工種」標籤,讓跨多案的工班知道現在在回哪一案的天數。"""
    if not assignment:
        return ""
    project = await db.get(Project, assignment.project_id)
    cat = assignment.category or ""
    return f"【{project.name if project else '案場'}】{cat}"


async def _ask_etc(db: AsyncSession, crew: Crew, assignment: CrewAssignment) -> list[dict]:
    """排隊制:入隊並提問。隊列空 → 直接問這案;非空 → 告知排隊、請先回隊首那案。"""
    n = await count_pending(db, crew.line_user_id, "crew_etc")
    await set_pending(db, crew.line_user_id, "crew_etc", str(assignment.id))
    label = await _etc_label(db, assignment)
    if n == 0:
        return [line_push.text_msg(
            f"{label}還要幾天完成？用平常的說法回覆就行（例：埋管1天、拉電1天，預計還要3天）"
        )]
    head = await db.get(CrewAssignment, await peek_pending(db, crew.line_user_id, "crew_etc"))
    head_label = await _etc_label(db, head)
    return [line_push.text_msg(
        f"這案的天數排在下一題。請先回覆 {head_label} 還要幾天，回完我會接著問{label}。"
    )]


async def handle_crew_text(db: AsyncSession, crew: Crew, text: str) -> list[dict]:
    """工班文字:查派工(今天/明天)或說明。"""
    if crew.line_user_id:
        ref = await pop_pending(db, crew.line_user_id, "crew_etc")
        if ref:
            n = await llm_client.parse_remaining_days(text.strip())
            if n is not None:
                assignment = await db.get(CrewAssignment, ref)
                if assignment and assignment.status == "done":
                    return [line_push.text_msg("這個工項已結案，不需要再回報進度了。")]
                label = await _etc_label(db, assignment)
                if assignment:
                    assignment.remaining_days = n
                    await db.commit()
                    try:
                        await _warn_downstream_conflict(db, assignment, n)
                    except Exception:
                        logger.exception("conflict check raised for assignment %s", assignment.id)
                if n == 0:
                    out = [line_push.text_msg(f"收到，{label}今天可完成，我更新進度了 👍")]
                else:
                    out = [line_push.text_msg(f"收到，{label}還要 {n} 天，我更新進度了 👍")]
                # 排隊制:還有別案待回天數 → 接著問下一案。
                next_ref = await peek_pending(db, crew.line_user_id, "crew_etc")
                if next_ref:
                    nxt = await db.get(CrewAssignment, next_ref)
                    out.append(line_push.text_msg(f"📬 那 {await _etc_label(db, nxt)} 還要幾天？"))
                return out
            # Null parse: pending already popped, fall through to normal handling

    if any(k in text for k in ("今天", "明天", "明日", "派工", "去哪", "案場", "進場", "排程")):
        day, label = _which_day(text)
        pairs = await _assignments_on(db, crew.id, day)
        if not pairs:
            return [line_push.text_msg(f"{label}({day.isoformat()})系統上沒有您的派工,請向統包確認排程。")]
        lines = [f"您{label}({day.isoformat()})的派工:"]
        for a, p in pairs:
            stage = a.category or "施工"
            addr = p.address or ""
            lines.append(f"• {p.name} — {stage} — {addr}（{a.date_start}~{a.date_end},{a.status}）")
        return [line_push.text_msg("\n".join(lines))]
    return [line_push.text_msg("您好!直接傳現場照片即可回報進度;或問我「今天去哪個案場」「明天派工」。")]


# ---------- 圖片回報 ----------
_CATEGORY_HINTS = ["拆除", "水電", "泥作", "砌磚", "木作", "天花", "油漆", "磁磚", "系統", "傢具", "燈具", "衛浴", "驗收"]


async def _guess_milestone(db: AsyncSession, project_id, category: str | None, caption: str) -> Milestone | None:
    """用 category / caption 關鍵字猜一個未完成里程碑;猜不到取第一個未完成。"""
    ms = (
        await db.execute(
            select(Milestone)
            .where(Milestone.project_id == project_id, Milestone.actual_date.is_(None))
            .order_by(Milestone.sort_order)
        )
    ).scalars().all()
    if not ms:
        return None
    hint = (category or "") + " " + (caption or "")
    for kw in _CATEGORY_HINTS:
        if kw in hint:
            for m in ms:
                if kw in m.name:
                    return m
    return ms[0]


async def _notify_staff(db: AsyncSession, report: CrewReport, project: Project, crew: Crew, milestone: Milestone | None) -> None:
    """推播所有 active Staff(統包+設計師),Flex + 通過/通過並完成/退回 按鈕。"""
    scoped = (await db.execute(
        select(StaffMember)
        .join(ProjectStaff, ProjectStaff.staff_id == StaffMember.id)
        .where(
            ProjectStaff.project_id == report.project_id,
            StaffMember.active.is_(True),
            StaffMember.line_user_id.is_not(None),
        )
        .distinct()
    )).scalars().all()
    if scoped:
        staff = scoped
    else:
        has_project_staff = (await db.execute(
            select(ProjectStaff.id)
            .where(ProjectStaff.project_id == report.project_id)
            .limit(1)
        )).scalar_one_or_none()
        if has_project_staff is None:
            staff = (await db.execute(
                select(StaffMember).where(
                    StaffMember.active.is_(True),
                    StaffMember.line_user_id.is_not(None),
                )
            )).scalars().all()
        else:
            staff = []
    flex = build_review_flex(report, project, crew, milestone)
    body_lines = _report_body_lines(report, project, crew, milestone)
    # 唯讀版:設計師收得到進度通知,但審查/完工由統包負責,不放操作按鈕。
    readonly = {
        "type": "flex",
        "altText": f"{crew.name} 回報 {project.name} 進度(僅通知)",
        "contents": {
            "type": "bubble",
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm",
                "contents": [
                    *[{"type": "text", "text": ln, "wrap": True, "size": "sm"} for ln in body_lines],
                    {"type": "text", "text": "(審查與完工確認由統包負責)", "wrap": True,
                     "size": "xs", "color": "#999999"},
                ],
            },
        },
    }
    for s in staff:
        # Map all active staff to Role.contractor so the crew->contractor lane delivers to
        # both contractor and designer recipients (crew->designer is default-deny in policy).
        if s.role == StaffRole.contractor:
            # 排隊審查:手上沒待審件 → 開卡;有 → 只通知排入,審完由 verify_handler 送下一件。
            n = await count_pending(db, s.line_user_id, "staff_review")
            if n == 0:
                payload = flex
            else:
                payload = line_push.text_msg(
                    f"📥 {crew.name} 回報【{project.name}】已排入待審第 {n + 1} 件。\n"
                    f"完成目前這件的審查後,我會自動送上下一件。"
                )
            await set_pending(db, s.line_user_id, "staff_review", str(report.id))
        else:
            payload = readonly
        await dispatch(Role.crew, Role.contractor, MessageType.progress_report, [payload], to=s.line_user_id)


def _report_body_lines(report: CrewReport, project: Project, crew: Crew, milestone: Milestone | None) -> list[str]:
    stage = milestone.name if milestone else "(未判定階段)"
    body_lines = [
        f"🔔 {crew.name} 回報進度",
        f"案場:{project.name}",
        f"階段:{stage}",
        f"照片:{len(report.photos)} 張",
    ]
    if report.note:
        body_lines.append(f"備註:{report.note}")
    return body_lines


def build_review_flex(report: CrewReport, project: Project, crew: Crew, milestone: Milestone | None) -> dict:
    """統包審查卡(通過/通過並完成/退回)。verify_handler 送「下一件待審」時也用此重建。"""
    body_lines = _report_body_lines(report, project, crew, milestone)
    rid = str(report.id)
    return {
        "type": "flex",
        "altText": f"{crew.name} 回報 {project.name} 進度,待驗證",
        "contents": {
            "type": "bubble",
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm",
                "contents": [{"type": "text", "text": ln, "wrap": True, "size": "sm"} for ln in body_lines],
            },
            "footer": {
                "type": "box", "layout": "vertical", "spacing": "sm",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#3a7a3a",
                     "action": {"type": "postback", "label": "通過並標記完成",
                                "data": f"action=approve_complete&report={rid}", "displayText": "通過並標記完成"}},
                    {"type": "button", "style": "secondary",
                     "action": {"type": "postback", "label": "通過(僅進度照)",
                                "data": f"action=approve&report={rid}", "displayText": "通過"}},
                    {"type": "button", "style": "secondary",
                     "action": {"type": "postback", "label": "退回",
                                "data": f"action=reject&report={rid}", "displayText": "退回"}},
                ],
            },
        },
    }


async def _finalize_report(db: AsyncSession, report: CrewReport, project: Project, crew: Crew, caption: str) -> None:
    """補上猜測里程碑、轉 pending_review、推播 Staff。"""
    milestone = await _guess_milestone(db, project.id, crew.category, caption)
    report.milestone_id = milestone.id if milestone else None
    report.status = CrewReportStatus.pending_review
    await db.commit()
    await db.refresh(report)
    await _notify_staff(db, report, project, crew, milestone)


async def handle_crew_image(db: AsyncSession, crew: Crew, message_id: str, caption: str) -> list[dict]:
    """工班傳照片 → 判案場 → 建待驗證回報。圖片即時抓下上 R2(失敗退佔位圖)。"""
    today = date.today()
    pairs = await _reportable_assignments(db, crew.id, today)

    if not pairs:
        all_pairs = await _crew_all_assignments(db, crew.id)
        if not all_pairs:
            return [line_push.text_msg("今天系統上沒有您的派工,請先向統包確認排程後再回報。")]
        not_started = [(a, p) for a, p in all_pairs if _assignment_situation(a, today) == "not_started"]
        if not_started:
            earliest_a, _ = min(not_started, key=lambda x: x[0].date_start)
            cat = earliest_a.category or crew.category or "工班"
            mmdd = earliest_a.date_start.strftime("%m/%d")
            return [line_push.text_msg(f"您的『{cat}』預計 {mmdd} 才進場，還沒開工。")]
        a0, _ = all_pairs[0]
        cat = a0.category or crew.category or "工班"
        return [line_push.text_msg(f"您的『{cat}』已結案，如需補報請洽統包。")]

    photo_url = await _store_line_image(message_id)

    if len(pairs) == 1:
        assignment, project = pairs[0]
        report = CrewReport(
            project_id=project.id, crew_id=crew.id, photos=[photo_url],
            line_message_ids=[message_id], note=caption or None,
            status=CrewReportStatus.pending_review,
        )
        db.add(report)
        await db.commit()
        await db.refresh(report)
        await _finalize_report(db, report, project, crew, caption or "")
        msgs = [line_push.text_msg("已收到,送統包驗證中 ✅")]
        if crew.line_user_id:
            msgs += await _ask_etc(db, crew, assignment)
        return msgs

    # 多案:建 awaiting_project,回快速按鈕讓工班選
    report = CrewReport(
        crew_id=crew.id, photos=[photo_url], line_message_ids=[message_id],
        note=caption or None, status=CrewReportStatus.awaiting_project,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    items = [
        {"type": "action", "action": {"type": "postback", "label": p.name[:20],
         "data": f"action=pick_project&report={report.id}&project={p.id}", "displayText": p.name}}
        for _, p in pairs[:13]
    ]
    return [{"type": "text", "text": "這張照片是哪個案場?", "quickReply": {"items": items}}]


async def handle_pick_project(db: AsyncSession, crew: Crew, report_id: str, project_id: str) -> list[dict]:
    """多案情境:工班選了案場 → 補 project_id → 轉待驗證 + 推播 Staff。"""
    report = await db.get(CrewReport, report_id)
    if not report or report.crew_id != crew.id or report.status != CrewReportStatus.awaiting_project:
        return [line_push.text_msg("這筆回報已處理或不存在。")]
    project = await db.get(Project, project_id)
    if not project:
        return [line_push.text_msg("找不到該案場。")]
    today = date.today()
    pairs = await _reportable_assignments(db, crew.id, today)
    if not any(p.id == project.id for _, p in pairs):
        all_pairs = await _crew_all_assignments(db, crew.id)
        proj_assignments = [(a, p) for a, p in all_pairs if p.id == project.id]
        if not proj_assignments:
            return [line_push.text_msg("您在這個案場沒有今日派工,無法回報。")]
        situations = [_assignment_situation(a, today) for a, _ in proj_assignments]
        if "not_started" in situations:
            a0 = next(a for a, _ in proj_assignments if _assignment_situation(a, today) == "not_started")
            cat = a0.category or crew.category or "工班"
            mmdd = a0.date_start.strftime("%m/%d")
            return [line_push.text_msg(f"您的『{cat}』預計 {mmdd} 才進場，還沒開工。")]
        a0, _ = proj_assignments[0]
        cat = a0.category or crew.category or "工班"
        return [line_push.text_msg(f"您的『{cat}』已結案，如需補報請洽統包。")]
    report.project_id = project.id
    await db.commit()
    await _finalize_report(db, report, project, crew, report.note or "")
    assignment = await _match_assignment(db, crew.id, project.id, date.today())
    msgs = [line_push.text_msg(f"已收到({project.name}),送統包驗證中 ✅")]
    if assignment and crew.line_user_id:
        msgs += await _ask_etc(db, crew, assignment)
    return msgs


# ---------- 統包/設計師 用 Line 建立工班(綁定前置)----------
_CREW_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


async def create_crew_with_code(
    db: AsyncSession, name: str, category: str | None
) -> tuple["Crew", str]:
    """Core helper: create a Crew with a fresh 6-char binding code.

    Shared by the Line '新增工班' command and the /setup/crews endpoint.
    Returns (crew, code).
    """
    code = "".join(secrets.choice(_CREW_CODE_ALPHABET) for _ in range(6))
    crew = Crew(name=name, category=category, binding_code=code, binding_status=BindingStatus.pending)
    db.add(crew)
    await db.commit()
    return crew, code


async def staff_create_crew(db: AsyncSession, text: str) -> list[dict]:
    """指令:新增工班 <名稱> <工種> → 建 Crew + 產生綁定碼。"""
    parts = text.replace("新增工班", "", 1).split()
    if not parts:
        return [line_push.text_msg("用法:新增工班 王師傅 水電")]
    name = parts[0]
    category = parts[1] if len(parts) > 1 else None
    crew, code = await create_crew_with_code(db, name, category)
    return [line_push.text_msg(f"已建立工班「{name}」({category or '未填工種'})。\n綁定碼:{code}\n請工班加機器人後輸入此碼完成綁定。")]
