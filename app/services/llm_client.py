"""Google Gemini API 封裝：意圖解析 + 回覆生成。

用 Google AI Studio 的 API key（generativelanguage），不需 GCP 專案 / Vertex 配額。
意圖解析回傳 JSON；回覆生成為繁體中文、台灣口語語氣。
"""
import json

from google import genai
from google.genai import types

from app.config import settings

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client(api_key=settings.gemini_api_key)
    return _client


VALID_INTENTS = {
    "progress_query",   # 工程進度、各階段已完成/待處理
    "material_query",   # 建材品牌型號色號、報價、工廠交期、安裝狀態
    "cost_query",       # 預算、追加款、付款
    "schedule_query",   # 工班進場排程、工班進度
    "design_query",     # 設計問題 / RFI（統包↔設計師疑義）
    "photo_request",    # 現場照片
    "warranty_request", # 保固申請狀態 / 報修
    "general_chat",     # 寒暄、其他
}

_INTENT_SYSTEM = """你是一個室內設計公司的案場管理助手，服務對象可能是業主、設計師或統包。
案場資訊如下：
<projects>{projects_json}</projects>
根據訊息判斷意圖並回傳 JSON（只回傳 JSON，不要其他文字）：
{{
  "intent": "progress_query | material_query | cost_query | schedule_query | design_query | photo_request | warranty_request | general_chat",
  "project_id": "UUID 或 null（若只有一個案場則自動填入）",
  "params": {{}}
}}
意圖判斷參考：
- 工程到哪了/還有幾天/哪些做完了/待處理 → progress_query
- 用什麼牌子/型號/色號/報價/多少錢一坪/工廠交期/裝好了沒 → material_query
- 總共花多少/有沒有追加款/付款 → cost_query
- 哪天進場/工班排程/誰在施工/工班做到哪 → schedule_query
- 設計問題/這裡要怎麼做/圖面疑義/RFI → design_query
- 照片/現場照 → photo_request
- 哪裡壞了/翹起來/保固/報修進度 → warranty_request"""


async def parse_intent(text: str, projects_json: list | dict) -> dict:
    """解析業主訊息意圖，回傳 {intent, project_id, params}。"""
    system = _INTENT_SYSTEM.format(projects_json=json.dumps(projects_json, ensure_ascii=False))
    resp = await _get_client().aio.models.generate_content(
        model=settings.gemini_model,
        contents=text,
        config=types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=0,
        ),
    )
    raw = (resp.text or "").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"intent": "general_chat", "project_id": None, "params": {}}

    if data.get("intent") not in VALID_INTENTS:
        data["intent"] = "general_chat"
    data.setdefault("project_id", None)
    data.setdefault("params", {})
    # 單一案場自動帶入
    if data["project_id"] is None and isinstance(projects_json, list) and len(projects_json) == 1:
        data["project_id"] = projects_json[0].get("id")
    return data


_SANITIZE_SYSTEM = (
    "你是室內設計公司「設計誠信」的文案審校助手。"
    "請將以下訊息改寫成符合公司語氣的繁體中文：實際（concrete）、專業（professional）、誠信（honest）。"
    "規則：\n"
    "1. 禁止捏造或更改任何事實資訊（日期、金額、數字、人名、地點）。\n"
    "2. 保留所有具體細節，只調整措辭與語氣。\n"
    "3. 輸出只需改寫後的訊息，不需前言或說明。"
)


async def sanitize_for_owner(text: str, message_type: str = "") -> str:
    """Rewrite text into company voice (實際/專業/誠信) for owner-facing messages.

    No-op (returns original text) when gemini_api_key is empty.
    Empty model output falls back to original text so no message is silently dropped.
    """
    if not settings.gemini_api_key:
        return text

    resp = await _get_client().aio.models.generate_content(
        model=settings.gemini_model,
        contents=text,
        config=types.GenerateContentConfig(
            system_instruction=_SANITIZE_SYSTEM,
            temperature=0,
        ),
    )
    return (resp.text or "").strip() or text


async def generate_reply(intent: dict, data: dict) -> str:
    """根據意圖與查得資料，生成繁體中文、台灣口語語氣的回覆。"""
    system = (
        "你是室內設計公司的案場管理助手。"
        "請用繁體中文、台灣口語、親切專業的語氣回覆業主。"
        "只根據提供的資料回答，不要捏造數字或日期。回覆精簡，重點清楚。"
    )
    payload = json.dumps({"intent": intent, "data": data}, ensure_ascii=False, default=str)
    resp = await _get_client().aio.models.generate_content(
        model=settings.gemini_model,
        contents=f"意圖與資料如下，請生成給業主的回覆：\n{payload}",
        config=types.GenerateContentConfig(system_instruction=system),
    )
    return (resp.text or "").strip()
