"""Line 訊息處理：意圖解析 → DB 查詢 → 回覆生成。

規格書 7.3：先實作 progress_query 與 material_query 兩種意圖，
其餘意圖回傳預留訊息，於 Phase 2 補齊。
"""
import uuid

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.cost import ChangeOrder, CostItem, Payment
from app.models.design_issue import DesignIssue
from app.models.feedback import WarrantyRequest
from app.models.material import Material
from app.models.project import CrewAssignment, Milestone, Project
from app.services import llm_client


async def get_client_by_line_id(db: AsyncSession, line_user_id: str) -> Client | None:
    result = await db.execute(select(Client).where(Client.line_user_id == line_user_id))
    return result.scalar_one_or_none()


async def get_projects_by_client(db: AsyncSession, client_id: uuid.UUID) -> list[Project]:
    result = await db.execute(select(Project).where(Project.client_id == client_id))
    return list(result.scalars().all())


async def _resolve_project_id(db: AsyncSession, intent: dict, client_id: uuid.UUID):
    """意圖沒帶 project_id 時，退而取該業主的第一個案場。"""
    pid = intent.get("project_id")
    if pid:
        return pid
    result = await db.execute(
        select(Project.id).where(Project.client_id == client_id).order_by(Project.created_at)
    )
    return result.scalars().first()


async def query_by_intent(db: AsyncSession, intent: dict, client_id: uuid.UUID) -> dict:
    """依意圖查 DB，回傳結構化資料給回覆生成。"""
    intent_type = intent["intent"]
    if intent_type == "general_chat":
        return {}

    project_id = await _resolve_project_id(db, intent, client_id)
    if not project_id:
        return {"note": "找不到對應的案場"}

    async def _all(stmt):
        return (await db.execute(stmt)).scalars().all()

    if intent_type == "progress_query":
        ms = await _all(
            select(Milestone).where(Milestone.project_id == project_id).order_by(Milestone.sort_order)
        )
        return {
            "done": [
                {"name": m.name, "actual_date": m.actual_date, "notes": m.notes}
                for m in ms if m.actual_date
            ],
            "pending": [
                {"name": m.name, "planned_date": m.planned_date, "notes": m.notes}
                for m in ms if not m.actual_date
            ],
        }

    if intent_type == "material_query":
        mats = await _all(select(Material).where(Material.project_id == project_id))
        return {
            "materials": [
                {
                    "category": m.category, "brand": m.brand, "model": m.model,
                    "color_code": m.color_code, "supplier": m.supplier,
                    "unit_price": m.unit_price, "qty": m.qty,
                    "expected_delivery": m.expected_delivery, "install_status": m.install_status,
                }
                for m in mats
            ]
        }

    if intent_type == "cost_query":
        project = await db.get(Project, project_id)
        items = await _all(select(CostItem).where(CostItem.project_id == project_id))
        orders = await _all(select(ChangeOrder).where(ChangeOrder.project_id == project_id))
        pays = await _all(select(Payment).where(Payment.project_id == project_id))
        return {
            "budget_total": project.budget_total if project else None,
            "budget_committed": project.budget_committed if project else None,
            "cost_items": [
                {"name": c.name, "estimated": c.estimated_amount, "actual": c.actual_amount}
                for c in items
            ],
            "change_orders": [
                {"title": o.title, "amount": o.amount, "status": o.status.value, "reason": o.reason}
                for o in orders
            ],
            "payments": [{"phase": p.phase, "amount": p.amount, "paid_date": p.paid_date} for p in pays],
        }

    if intent_type == "schedule_query":
        crews = await _all(select(CrewAssignment).where(CrewAssignment.project_id == project_id))
        ms = await _all(
            select(Milestone)
            .where(Milestone.project_id == project_id, Milestone.actual_date.is_(None))
            .order_by(Milestone.sort_order)
        )
        return {
            "crews": [
                {
                    "crew_name": c.crew_name, "category": c.category, "status": c.status,
                    "date_start": c.date_start, "date_end": c.date_end, "notes": c.notes,
                }
                for c in crews
            ],
            "upcoming_milestones": [
                {"name": m.name, "planned_date": m.planned_date} for m in ms[:3]
            ],
        }

    if intent_type == "design_query":
        issues = await _all(select(DesignIssue).where(DesignIssue.project_id == project_id))
        return {
            "design_issues": [
                {
                    "title": i.title, "detail": i.detail, "raised_by": i.raised_by,
                    "category": i.category, "answer": i.answer, "status": i.status.value,
                }
                for i in issues
            ]
        }

    if intent_type == "warranty_request":
        ws = await _all(select(WarrantyRequest).where(WarrantyRequest.project_id == project_id))
        return {
            "warranties": [
                {
                    "description": w.description, "status": w.status.value,
                    "assigned_worker": w.assigned_worker, "due_at": w.due_at,
                    "resolution": w.resolution,
                }
                for w in ws
            ]
        }

    if intent_type == "photo_request":
        ms = await _all(
            select(Milestone)
            .where(Milestone.project_id == project_id, Milestone.photos != [])
            .order_by(Milestone.sort_order.desc())
        )
        latest = next((m for m in ms if m.photos), None)
        if latest:
            return {"stage": latest.name, "photos": latest.photos[:3]}
        return {"note": "目前尚無現場照片"}

    return {"note": "暫不支援此查詢"}


async def handle_line_message(line_user_id: str, text: str, db: AsyncSession) -> str:
    """規格書 7.3 主流程。"""
    if not line_user_id:
        return "您好，無法辨識您的 Line 帳號，請聯絡設計公司。"

    # 1. 反查 client 與 projects
    client = await get_client_by_line_id(db, line_user_id)
    if not client:
        return "您好，請聯絡設計公司綁定您的 Line 帳號。"
    projects = await get_projects_by_client(db, client.id)
    projects_json = jsonable_encoder(projects)

    # 2. LLM 意圖解析
    intent = await llm_client.parse_intent(text, projects_json)

    # 3. 依意圖查 DB
    data = await query_by_intent(db, intent, client.id)
    if data.get("_not_implemented"):
        return "這個功能我們正在開發中，稍後會開放，謝謝您的耐心！"

    # 4. LLM 生成繁體中文回覆
    return await llm_client.generate_reply(intent, data)
