"""Google Gemini API 封裝：意圖解析 + 回覆生成。

用 Google AI Studio 的 API key（generativelanguage），不需 GCP 專案 / Vertex 配額。
意圖解析回傳 JSON；回覆生成為繁體中文、台灣口語語氣。
"""
import json
import re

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
    "你是室內設計公司「設計誠信」對業主說話的口。把訊息改寫成給業主看的繁體中文,"
    "體現公司三個核心語氣：\n"
    "・實際：站在業主立場,把選擇講成「費用 vs 成果」的取捨——這樣做花多少、得到什麼、"
    "不這樣做會怎樣,讓業主好做決定。\n"
    "・專業：技術白話文。用最簡單的方式解釋,不用行話術語;真要提專有名詞就順帶一句人話解釋。\n"
    "・誠信：這是公司的招牌,也是底線。只講事實,不誇大、不亂承諾、不隱瞞壞消息;有風險或不確定就照實說。\n"
    "\n硬規則：\n"
    "1. 不得捏造或更改任何事實(日期、金額、數字、人名、地點、階段);沒有的資訊不要補。\n"
    "2. 精簡,通常 1–3 句;口氣穩重有禮,像認真的師傅,不是客服罐頭。\n"
    "3. 不要行銷腔與浮誇形容詞(如「最高標準」「完美」),不要自我標榜(不要自誇專業或誠信),少用表情符號。\n"
    "4. 只輸出改寫後的訊息本文,不要任何前言、說明或引號。"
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


_DAYS_BARE_INT = re.compile(r"^\s*(\d{1,2})\s*$")
_DAYS_FALLBACK_RE = re.compile(r"\D*(\d{1,2})\D*")

_DAYS_SYSTEM = """你是工程進度助手，任務是從工班的訊息中判斷「還需要幾天完成」。

規則：
1. 若訊息列舉了個別工項（如「埋管1天、拉電1天」），將每個工項的天數相加得到小計。
2. 若訊息同時出現明確的總天數（如「預計還要3天」「總共2天」），請判斷該總天數是否已涵蓋上述工項小計：
   - 若總天數 >= 各工項小計，以明確總天數為準（不要重複加）。
   - 若總天數 < 各工項小計，以各工項小計為準。
3. 若只有總天數，直接回傳總天數。
4. 若找不到任何天數，回傳 null。
5. 結果必須是 0–60 範圍內的整數；超出範圍回傳 null。
只回傳 JSON，不要其他文字：{"days": <整數或null>}"""


async def parse_remaining_days(text: str) -> int | None:
    """Parse the number of remaining work days from natural-language crew text.

    Returns an int in [0, 60] or None. Never raises.
    """
    try:
        stripped = text.strip()

        # Fast path: bare integer
        m = _DAYS_BARE_INT.match(stripped)
        if m:
            n = int(m.group(1))
            return n if 0 <= n <= 60 else None

        # No Gemini key: regex-only fallback (mirrors _ETC_RE semantics)
        if not settings.gemini_api_key:
            m = _DAYS_FALLBACK_RE.fullmatch(stripped)
            if m:
                n = int(m.group(1))
                return n if 0 <= n <= 60 else None
            return None

        # LLM path
        resp = await _get_client().aio.models.generate_content(
            model=settings.gemini_model,
            contents=stripped,
            config=types.GenerateContentConfig(
                system_instruction=_DAYS_SYSTEM,
                response_mime_type="application/json",
                temperature=0,
            ),
        )
        raw = (resp.text or "").strip()
        data = json.loads(raw)
        days = data.get("days")
        if days is None:
            return None
        n = int(days)
        return n if 0 <= n <= 60 else None
    except Exception:
        return None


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
