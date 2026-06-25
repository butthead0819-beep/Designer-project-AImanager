"""Anthropic Claude API 封裝：意圖解析 + 回覆生成。

意圖解析使用 claude-sonnet-4-6，system prompt 見規格書 4.3 節。
回應只能是 JSON，不接受任何前綴說明文字。
"""
import json

from anthropic import AsyncAnthropicVertex

from app.config import settings

_client: AsyncAnthropicVertex | None = None


def _get_client() -> AsyncAnthropicVertex:
    global _client
    if _client is None:
        # 認證走 GCP ADC；project_id / region 由 .env 提供
        _client = AsyncAnthropicVertex(
            project_id=settings.gcp_project_id, region=settings.vertex_region
        )
    return _client


VALID_INTENTS = {
    "progress_query",
    "material_query",
    "cost_query",
    "photo_request",
    "schedule_query",
    "warranty_request",
    "general_chat",
}

_INTENT_SYSTEM = """你是一個室內設計公司的案場管理助手。
業主的案場資訊如下：
<projects>{projects_json}</projects>
根據業主的訊息，判斷意圖並回傳 JSON（只回傳 JSON，不要其他文字）：
{{
  "intent": "progress_query | material_query | cost_query | photo_request | schedule_query | warranty_request | general_chat",
  "project_id": "UUID 或 null（若業主只有一個案場則自動填入）",
  "params": {{}}
}}"""


async def claude_parse_intent(text: str, projects_json: list | dict) -> dict:
    """解析業主訊息意圖，回傳 {intent, project_id, params}。"""
    system = _INTENT_SYSTEM.format(projects_json=json.dumps(projects_json, ensure_ascii=False))
    resp = await _get_client().messages.create(
        model=settings.claude_intent_model,
        max_tokens=512,
        system=system,
        messages=[{"role": "user", "content": text}],
    )
    raw = resp.content[0].text.strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # 退路：無法解析時當作一般聊天
        return {"intent": "general_chat", "project_id": None, "params": {}}

    if data.get("intent") not in VALID_INTENTS:
        data["intent"] = "general_chat"
    data.setdefault("project_id", None)
    data.setdefault("params", {})
    # 單一案場自動帶入
    if data["project_id"] is None and isinstance(projects_json, list) and len(projects_json) == 1:
        data["project_id"] = projects_json[0].get("id")
    return data


async def claude_generate_reply(intent: dict, data: dict) -> str:
    """根據意圖與查得資料，生成繁體中文、台灣口語語氣的回覆。"""
    system = (
        "你是室內設計公司的案場管理助手。"
        "請用繁體中文、台灣口語、親切專業的語氣回覆業主。"
        "只根據提供的資料回答，不要捏造數字或日期。回覆精簡，重點清楚。"
    )
    user = json.dumps({"intent": intent, "data": data}, ensure_ascii=False, default=str)
    resp = await _get_client().messages.create(
        model=settings.claude_reply_model,
        max_tokens=800,
        system=system,
        messages=[{"role": "user", "content": f"意圖與資料如下，請生成給業主的回覆：\n{user}"}],
    )
    return resp.content[0].text.strip()
