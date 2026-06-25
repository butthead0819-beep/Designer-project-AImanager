# 設計誠信 Design Trust — 後端 API

FastAPI（Python 3.12）+ SQLAlchemy 2.0 async + PostgreSQL 16 + Redis 7。
規格書見 `../design-trust-spec.docx` 第 3、4、7 節。

## 快速開始

```bash
# 1. 啟動本地資料庫（在 repo 根目錄）
cd ..
docker context use colima      # 若用 colima
docker compose up -d

# 2. 安裝相依套件
cd design-trust-api
uv sync

# 3. 設定環境變數
cp .env.example .env           # 至少填好需申請的 API key（見 ../CREDENTIALS_CHECKLIST.md）

# 4. 建立資料庫 schema
uv run alembic revision --autogenerate -m "init schema"
uv run alembic upgrade head

# 5. 啟動
uv run uvicorn app.main:app --reload
# → http://localhost:8000/docs
```

## 已實作（Phase 1 骨幹）

- `models/` — 全部 9 張表（Client / Project / Milestone / CrewAssignment /
  CostItem / ChangeOrder / Payment / Material / Feedback / WarrantyRequest）
- `routers/projects.py` — 案場完整 CRUD（建立時自動帶入 9 個預設里程碑）
- `routers/milestones.py` — 里程碑 CRUD + 完成打卡 + 照片上傳（R2）
- `routers/costs.py` — 成本項目 / 變更單狀態機 / 付款
- `routers/materials.py` — 建材清冊
- `routers/track.py` — 業主追蹤頁（公開唯讀，token 即授權）
- `routers/line_webhook.py` — Line webhook 骨架（簽章驗證 + 事件分派）
- `services/line_handler.py` — 已實作 `progress_query`、`material_query` 兩種意圖
- `services/claude_client.py` — 意圖解析 + 回覆生成（claude-sonnet-4-6）

## 待辦（Phase 2+）

- `line_handler` 其餘 5 種意圖
- `push_notify` 接上真正的 Line Push API
- 工班 crews 表、衝突偵測 view、完工 PDF 匯出、保固追蹤
- Supabase JWT 驗證 middleware（admin 路由保護）

## 測試

```bash
uv run pytest
```
