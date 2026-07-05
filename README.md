# 設計誠信 Design Trust — 室內設計案場管理平台

依 `design-trust-spec.docx`（v1.0）scaffold 的單一 monorepo 工作區。

```
.
├── design-trust-spec.docx       # 系統設計規格書（來源）
├── CREDENTIALS_CHECKLIST.md     # 外部服務申請清單（API key 都還沒辦）
├── docker-compose.yml           # 本地 PostgreSQL 16 + Redis 7
├── design-trust-api/            # FastAPI 後端（Python 3.12 / uv）
└── design-trust-web/            # Next.js 14 前端（前台 + 後台）
```

## 前置工作狀態

| 項目 | 狀態 |
|------|------|
| uv（Python 套件管理） | ✅ 已安裝 |
| Docker 引擎（Colima，免 sudo） | ✅ 已安裝 |
| PostgreSQL 16 + Redis 7 容器 | ✅ 已啟動（healthy） |
| 後端 scaffold + 相依套件 | ✅ 完成，`uv sync` 已跑 |
| DB schema（alembic migration） | ✅ 已套用，10 張表 + 端對端測試通過 |
| 前端 scaffold + 相依套件 | ✅ 完成，`npm run build` 通過 |
| 外部服務 API key | ⬜ 未申請 → 見 `CREDENTIALS_CHECKLIST.md` |

## 一次啟動全部（本地）

```bash
# 1. 資料庫（若 colima 未啟動：colima start）
docker context use colima
docker compose up -d

# 2. 後端 → http://localhost:8000/docs
cd design-trust-api
cp -n .env.example .env
uv run uvicorn app.main:app --reload

# 3. 前端 → http://localhost:3000（另一個終端機）
cd design-trust-web
cp -n .env.example .env.local
npm run dev
```

不填任何 API key 也能看畫面與操作案場 / 里程碑。
照片上傳需 R2、admin 登入需 Supabase、Line 對話需 Anthropic + Line（見 checklist）。

## 開發路線圖

規格書第 5 節：**Phase 1 骨幹**（本次 scaffold 完成大部分後端 + 前端骨架）→
**Phase 2 Line 整合** → **Phase 3 管理功能**。各模組現況見兩個子專案的 README。

## 停止本地服務

```bash
docker compose down        # 停 DB（資料保留在 volume）
colima stop                # 停整個 Docker 引擎
```
