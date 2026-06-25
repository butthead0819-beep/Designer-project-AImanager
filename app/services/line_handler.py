"""Line 訊息處理：意圖解析 → DB 查詢 → 回覆生成。

規格書 7.3：先實作 progress_query 與 material_query 兩種意圖，
其餘意圖回傳預留訊息，於 Phase 2 補齊。
"""
import uuid

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client
from app.models.material import Material
from app.models.project import Milestone, Project
from app.services import claude_client


async def get_client_by_line_id(db: AsyncSession, line_user_id: str) -> Client | None:
    result = await db.execute(select(Client).where(Client.line_user_id == line_user_id))
    return result.scalar_one_or_none()


async def get_projects_by_client(db: AsyncSession, client_id: uuid.UUID) -> list[Project]:
    result = await db.execute(select(Project).where(Project.client_id == client_id))
    return list(result.scalars().all())


async def query_by_intent(db: AsyncSession, intent: dict, client_id: uuid.UUID) -> dict:
    """依意圖查 DB，回傳結構化資料給回覆生成。"""
    intent_type = intent["intent"]
    project_id = intent.get("project_id")

    if intent_type == "progress_query" and project_id:
        result = await db.execute(
            select(Milestone)
            .where(Milestone.project_id == project_id)
            .order_by(Milestone.sort_order)
        )
        milestones = result.scalars().all()
        return {
            "milestones": [
                {
                    "name": m.name,
                    "planned_date": m.planned_date,
                    "actual_date": m.actual_date,
                    "done": m.actual_date is not None,
                }
                for m in milestones
            ]
        }

    if intent_type == "material_query" and project_id:
        result = await db.execute(select(Material).where(Material.project_id == project_id))
        materials = result.scalars().all()
        return {
            "materials": [
                {
                    "category": m.category,
                    "brand": m.brand,
                    "model": m.model,
                    "color_code": m.color_code,
                }
                for m in materials
            ]
        }

    # 其餘意圖 Phase 2 補齊（cost_query / photo_request / schedule_query / warranty_request）
    if intent_type == "general_chat":
        return {}
    return {"_not_implemented": intent_type}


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

    # 2. Claude 意圖解析
    intent = await claude_client.claude_parse_intent(text, projects_json)

    # 3. 依意圖查 DB
    data = await query_by_intent(db, intent, client.id)
    if data.get("_not_implemented"):
        return "這個功能我們正在開發中，稍後會開放，謝謝您的耐心！"

    # 4. Claude 生成繁體中文回覆
    return await claude_client.claude_generate_reply(intent, data)
