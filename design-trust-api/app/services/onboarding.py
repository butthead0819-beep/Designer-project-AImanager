"""Fixed onboarding guide templates for each role.

All strings are 繁體中文, warm-professional (設計誠信 voice), Line-friendly (<= 12 lines),
and contain at least one bracketed example so tests can assert presence.
"""

OWNER_GUIDE = (
    "您可以隨時問我：\n"
    "• 進度 →「進度到哪了？」\n"
    "• 材料 →「這批磁磚是什麼？」\n"
    "• 成本 →「目前費用多少？」\n"
    "• 工期 →「大概什麼時候完工？」\n"
    "• 照片 →「最新現場照片」\n"
    "\n"
    "有問題也可直接傳照片＋文字，我會轉達設計師。\n"
    "里程碑完成時系統會自動通知您，不需要主動查詢。\n"
    "\n"
    "如不再需要通知，回覆「解除綁定」即可。"
)

CREW_GUIDE = (
    "以下是使用說明：\n"
    "• 回報進度：直接傳現場照片即可\n"
    "• 有多個案場時，系統會請您選擇\n"
    "• 查派工：輸入「今天去哪」或「明天去哪」\n"
    "• 照片送出後，統包驗證完成會通知您\n"
    "  （通過 ✅ 或退回 🔄 皆會即時推播）"
)

STAFF_GUIDE = (
    "內部指令說明：\n"
    "• 新增工班：「新增工班 王師傅 水電」\n"
    "• 驗收工班回報後，點 Flex 按鈕操作：\n"
    "  - 通過並完成（標記里程碑完成）\n"
    "  - 通過（僅記錄進度照）\n"
    "  - 退回＋原因（輸入原因後送出）\n"
    "• 設計師回覆業主提問：直接輸入答案即可，系統自動轉達\n"
    "• 每天 08:00 系統提醒當日待驗項目"
)
