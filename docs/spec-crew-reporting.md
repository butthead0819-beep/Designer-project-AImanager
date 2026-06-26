# 規格:工班通報與派工模組(Crew Reporting & Dispatch)

狀態:Ready for Implementation　撰寫:2026-06-27　所屬:設計誠信 Design Trust 後端(design-trust-api)

## Context(為何做)

室內設計案場的核心痛點是「進度可驗證 + 資訊透明」。工班在現場最清楚進度,但若讓工班直接面對業主,會因半成品狀態、口氣、認知落差產生爭執。本模組讓**工班只透過私訊機器人回報**,經**統包/設計師驗證後才上架**給業主——業主看到的每筆進度與照片都是把關過的。同時讓工班能用機器人查自己的派工(今天/明天去哪個案場)。

利害關係人:
- **工班**:省去打電話問派工;回報只需傳照片。
- **統包/設計師**:現場用手機(Line)或後台一鍵驗證,品質可控。
- **業主**:只收到已驗證的乾淨進度,信任感提升。

## Current State(現況,已驗證)

- Line webhook 目前只認**業主**:[line_handler.py:162-170](../app/services/line_handler.py#L162-L170) 用 `line_user_id` 反查 `Client`,查無就回「請聯絡設計公司綁定」。沒有工班/統包/設計師身分。
- webhook 只處理**文字**訊息:[routers/line_webhook.py](../app/routers/line_webhook.py) 只取 `message.type == "text"`,沒有圖片、沒有 postback(按鈕)事件。
- `CrewAssignment`([models/project.py](../app/models/project.py))的工班是**字串 `crew_name`**,沒有獨立 Crew 實體、沒有綁 Line。已有 `category`、`date_start/date_end`、`status`、`notes`。
- `Milestone` 已有 `photos[]`(R2 URL)、`actual_date`、`notified_at`。
- 進度照目前由 admin 透過 [milestones.py](../app/routers/milestones.py) 的 `/complete`、`/photos` 端點更新,**無工班來源、無驗證閘**。
- 推播 [push_notify.py](../app/services/push_notify.py) 已有里程碑完成 / 變更單建立的骨架,但尚未接真正 Line Push(目前 log)。
- 意圖解析 [llm_client.py](../app/services/llm_client.py) 已有 8 種意圖(progress/material/cost/schedule/design/photo/warranty/general);**角色不分**。

## Proposed Change

### 核心原則:身分分支 + 單向隔離

webhook 入口先用 `line_user_id` 解析來人角色(Crew / Staff / Client),再走不同分支。**工班分支永遠不呼叫業主推播、不讀業主/成本資料;業主端更新只從「驗證通過」那一步發出。** 這是用程式強制的資訊緩衝層。

```
工班(私訊) ──查派工 / 傳照片回報──▶ webhook(crew 分支)
                                        │ 建 CrewReport(待驗證)
                                        ▼
                          推播 統包+設計師(Flex 按鈕)/ 後台佇列
                                        │ 任一人 通過 / 通過並完成 / 退回
                        ┌───────────────┴───────────────┐
                     通過                              退回
            照片掛 milestone、(選)設完工日           Line 通知工班帶原因
            ★此時才★ 推播業主 + 業主可見            業主完全看不到
```

### 已鎖定的決定(本規格基準)

1. **工班綁定**:統包(已綁的 Staff)在後台或 Line 建立 Crew → 系統產生一次性 `binding_code` → 工班加機器人後傳 code → 比對成功才綁 `line_user_id`、`binding_status=active`。首版後台未上線前,統包用 Line 指令建立工班並取得 code。第一個 Staff 用 seed 腳本綁定(bootstrap)。
2. **完成判斷**:工班一律以「進度回報」傳;**由驗證者決定**「通過並標記完成(設 `actual_date`)」或「通過(僅進度照)」。
3. **多人驗證**:統包與設計師同權,**任一人先動作即生效**;記錄 `reviewed_by_staff_id`。
4. **退回**:Line 通知工班帶原因;工班補拍視為**新一筆** CrewReport,原筆保留 `rejected`(留痕)。
5. **對應里程碑**:用 Crew `category` + LLM 從文字**猜一個里程碑當預設**,驗證者可改。

### 資料模型(新增 / 修改)

```python
# 新表:Crew(工班身分)
class Crew(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "crews"
    name: str(120)
    category: str(40) | None          # 主要工種:水電/木作/泥作…
    phone: str(40) | None
    line_user_id: str(80) | None unique index   # 綁定後填入
    binding_code: str(12) | None      # 一次性綁定碼
    binding_status: Enum(unbound|pending|active) = unbound
    active: bool = True

# 新表:StaffMember(統包/設計師,驗證者)
class StaffMember(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "staff_members"
    name: str(120)
    role: Enum(designer|contractor)   # 兩者皆可驗證
    line_user_id: str(80) | None unique index
    email: str(160) | None            # 之後接 Supabase 後台登入
    active: bool = True

# 新表:CrewReport(待驗證暫存區)
class CrewReport(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "crew_reports"
    project_id: FK(projects, CASCADE) index
    crew_id: FK(crews) index
    milestone_id: FK(milestones, SET NULL) | None    # 猜的預設,驗證可改
    photos: ARRAY(str) = []           # R2 URL(R2 上線前存佔位或 Line content id)
    note: Text | None                 # 工班選填文字
    gps_lat: Numeric | None
    gps_lng: Numeric | None
    gps_verified: bool | None         # 與案場地址比對結果(對不上=False 警示,不擋)
    status: Enum(pending_review|approved|rejected) = pending_review
    mark_completed: bool = False       # 驗證者標記階段完成時 True
    reviewed_by_staff_id: FK(staff_members) | None
    reviewed_at: datetime | None
    reject_reason: Text | None

# 修改:CrewAssignment 增加 crew_id 連到 Crew(保留 crew_name 顯示用、向後相容)
class CrewAssignment(...):
    crew_id: FK(crews, SET NULL) | None index   # 新增
    # 既有 crew_name/category/date_start/date_end/status/notes 不動
```

遷移注意:`crews.binding_status`、`staff_members.role`、`crew_reports.status` 為 NOT NULL enum,需 `server_default`(沿用先前 install_status 的教訓)。

### 身分解析(webhook 入口)

```
resolve_actor(line_user_id):
    crew = Crew where line_user_id=? and binding_status=active  → ("crew", crew)
    staff = StaffMember where line_user_id=? and active         → ("staff", staff)
    client = Client where line_user_id=?                        → ("client", client)
    else → ("unknown", None)
```
路由:crew → 工班分支;staff → 驗證/管理分支;client → 既有業主分支(不變);unknown → 綁定引導。

### 流程

**F1. 工班綁定**
1. 統包建立 Crew(name, category)→ 產生一次性 `binding_code`,`binding_status=pending`。
2. 工班加機器人、傳 code → 比對 pending 的 code → 綁 `line_user_id`、`active`、清除 code。
3. unknown 使用者傳訊息 → 回「請向統包索取綁定碼後輸入」。

**F2. 工班查派工(新意圖 `crew_schedule_query`)**
- 觸發:「今天去哪」「明天哪個案場」「我下一場」。
- 解析 crew → 查 `CrewAssignment where crew_id=crew.id and 日期涵蓋 今天/明天`(從文字判 today/tomorrow)。
- 回:案名、地址、施工階段(對應 milestone)、日期/時段、status。**只回該工班自己的派工。**

**F3. 工班回報(圖片訊息)**
1. webhook 收到 `message.type == "image"` 且來人=crew。
2. 判案場:`CrewAssignment` 中 crew_id=crew、日期涵蓋今天的案場。1 案自動;>1 案回 Line 快速按鈕讓工班選;0 案回「今天沒有您的派工,請確認」。
3. (選)GPS:若工班另傳位置訊息,與案場地址 geocode 比對 → `gps_verified`;對不上**只警示不擋**。
4. 猜里程碑:crew.category + LLM 從 caption 抓階段 → 該案中最接近的未完成 milestone。
5. 取圖:Line Content API `GET /v2/bot/message/{messageId}/content` → 上傳 R2 → URL(R2 上線前:存 Line content id / 佔位 URL)。
6. 建 `CrewReport(pending_review, photos=[url], note, milestone_id=guess)`。
7. 推播所有 active StaffMember:Flex(縮圖+案名+階段+工班+note)+ 按鈕「通過」「通過並標記完成」「退回」。
8. 回工班:「已收到,送統包驗證中 ✅」。

**F4. 驗證(Line Flex postback 或 後台網頁)**
- Staff 按鈕 → postback event 帶 report_id + action。
- 若 report 已非 pending → 回「已由 ○○○ 處理過」(防重複)。
- **通過 / 通過並標記完成**:`report.photos` 併入 `milestone.photos`;若標記完成 → `milestone.actual_date=today`、`notified_at`;`report.status=approved`、記 reviewer/time。**接著才**推播業主「[階段] 進度更新/完成,附照片」。回工班「已通過」。
- **退回**:`status=rejected` + `reject_reason`;Line 通知工班帶原因。業主不收任何東西、里程碑不變。
- 後台網頁佇列:列 pending、同樣三動作(需 Supabase 登入)。

### 隔離強制(驗收重點)

- 工班分支的所有 handler **不得**呼叫業主推播、不得回傳業主/成本資料。
- 業主端的可見更新與推播**只能**從 F4 的「通過」路徑發出。
- 以測試鎖死(見驗收 #10)。

## Acceptance Criteria(可驗收、pass/fail)

1. 未綁定的 Line 使用者傳訊息 → 收到綁定引導,**無法**查派工或回報。
2. 工班問「今天去哪」→ 只回**自己**今天的派工(他人派工不出現)。
3. 工班(1 個當天派工)傳照片 → 建立 `CrewReport(pending_review)`、milestone 有猜值、統包+設計師收到推播;**業主此時查無任何更新**。
4. 工班(>1 當天派工)傳照片 → 機器人以快速按鈕詢問案場,報告連到所選案。
5. 工班(0 當天派工)傳照片 → 不靜默誤掛,回提示。
6. Staff 按「通過並標記完成」→ 照片進 `milestone.photos`、`actual_date` 設定、業主**收到一次**推播;`report.status=approved` 且 reviewer 有記錄。
7. Staff 按「退回」並填原因 → 工班 Line 收到原因、`status=rejected`、業主未收到、milestone 不變。
8. 第二位 Staff 對已處理的 report 動作 → 回「已處理」,**無重複效果**。
9. 業主查進度只看得到 **approved** 的照片(pending 永不出現)。
10. 工班身分**無法**觸發業主推播、無法讀業主/成本資料(隔離測試)。
11. (Supabase 後)後台佇列列出 pending 並可執行同樣通過/退回。
12. (R2 後)照片確實經 Line Content API 取得並存入 R2,URL 落庫。

## Testing Plan

| 層 | 測什麼 | 數量 |
|---|---|---|
| Unit | resolve_actor 分流、crew 當天派工查詢、milestone 猜測、approve 併圖+設完工日邏輯 | +6 |
| Integration | 綁定流程、回報→pending→通過→業主可見、退回→工班通知、重複驗證防護、隔離(crew 不能觸發業主推播) | +6 |
| E2E(模擬 Line) | 圖片 webhook → CrewReport;postback → approve → milestone 更新 + 業主 push | +2 |

## Rollback

新增表/欄位皆為 additive。功能掛在 webhook 角色路由後;若出問題,把入口改回現行「只認 Client」的 `handle_line_message`,並 `alembic downgrade` 移除新表/欄位即可。業主端與既有功能不受影響。

## Effort(人工估 / CC 大幅縮短)

| 區塊 | 人工 |
|---|---|
| schema + migration(Crew/Staff/CrewReport + crew_id) | ~2h |
| webhook 角色路由 + crew_schedule_query | ~3h |
| 工班回報流程(判案場/猜階段/建 report) | ~4h |
| Flex 驗證 + 通過→里程碑/業主推播 + 退回 | ~4h |
| 綁定流程 + bootstrap | ~2h |
| 測試 | ~4h |
| (B) Line Content API → R2 | ~2h |
| (C) 後台網頁驗證佇列 | ~4h |

## Files Reference

| 檔案 | 變更 |
|---|---|
| `app/models/crew.py` | 新增 Crew |
| `app/models/staff.py` | 新增 StaffMember |
| `app/models/crew_report.py` | 新增 CrewReport |
| `app/models/project.py` | CrewAssignment 加 `crew_id` |
| `app/models/__init__.py` | 匯入新表 |
| `alembic/versions/*` | 新 migration(server_default 注意) |
| `app/routers/line_webhook.py` | 角色路由、image 事件、postback 事件 |
| `app/services/line_handler.py` | crew 分支、crew_schedule_query、回報流程 |
| `app/services/llm_client.py` | crew_schedule_query 意圖 + 階段猜測 prompt |
| `app/services/push_notify.py` | Staff Flex 推播、通過後業主推播 |
| `app/services/r2_client.py` | Line Content API 取圖 + R2 上傳(B) |
| `app/routers/crew_reports.py` | 後台佇列 API(C) |
| `design-trust-web/src/app/admin/...` | 驗證佇列 UI(C) |

## Out of Scope

- 仲裁角色 / 設計師統包僵局升級(先不做)。
- 工班自助修改派工。
- 業主 ↔ 工班直接對話。
- 每案的 Staff 指派(v1 全公司 active Staff 皆收通知;per-project 指派為未來)。

## Dependencies & Build Order

**可先做(不需任何帳號)— Phase A**
1. 身分層 + Crew/StaffMember/CrewReport 表 + CrewAssignment.crew_id + migration。
2. webhook 角色路由 + `crew_schedule_query`(查派工)。
3. 工班回報流程(判案場/猜階段/建 pending report)——**圖片暫存 Line content id 或佔位 URL**,先不接 R2。
4. Flex 驗證(通過/通過並完成/退回)+ 通過→里程碑更新 + 業主推播 + 退回通知。
5. 綁定流程(statff 用 Line 指令建工班;首位 staff 用 seed bootstrap)。
6. 測試(含隔離測試)。

**需 Cloudflare R2 — Phase B**
7. Line Content API 取原圖 → R2 上傳,取代佔位 URL。

**需 Supabase Auth — Phase C**
8. 後台網頁驗證佇列 + Staff 後台登入。

> 結論:整條「回報 → 驗證 → 上架 → 業主可見」的邏輯與 Line 驗證**現在就能做完(Phase A)**;只有「真實照片儲存」等 R2、「網頁驗證」等 Supabase。
