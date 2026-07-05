# 外部服務申請清單 — 設計誠信 Design Trust

開始開發前需要的帳號與 API key。目前**都尚未申請**。
申請後填入 `design-trust-api/.env` 與 `design-trust-web/.env.local`。

> 本地 PostgreSQL 16 / Redis 7 已用 Docker（Colima）跑起來，**不需另外申請**。

---

## 1. Gemini API（Google AI Studio）　[Phase 2 才會用到，但建議先辦]
- 用途：Line 訊息意圖解析 + 回覆生成（gemini-2.5-flash）。
- 改用 Gemini 的原因：Anthropic console 刷卡過不了、Vertex Claude 又要等配額審核；
  Gemini AI Studio 金鑰即時拿、免費層夠開發，無痛。
- 申請：<https://aistudio.google.com/app/apikey> → Create API key（複製 `AIza...`）。
- 填入後端：`GEMINI_API_KEY`、`GEMINI_MODEL`（預設 `gemini-2.5-flash`）。

## 2. Line Messaging API　[Phase 2]
- 用途：業主 webhook 接收 + 主動推播。
- 申請：<https://developers.line.biz/console> → 建立 Provider → Messaging API channel。
- 取得：`LINE_CHANNEL_ACCESS_TOKEN`（長期）、`LINE_CHANNEL_SECRET`。
- Webhook URL 之後設為 `https://<你的後端網域>/webhook/line`。
- 填入後端：`LINE_CHANNEL_ACCESS_TOKEN`、`LINE_CHANNEL_SECRET`

## 3. Cloudflare R2　[Phase 1 — 照片上傳會用到]
- 用途：里程碑照片、變更單圖示、建材照片儲存（S3 相容）。
- 申請：Cloudflare Dashboard → R2 → 建立 bucket（建議命名 `design-trust`）。
- 建立 R2 API Token（取得 Access Key ID / Secret）。
- 開啟 bucket 的公開存取或綁定自訂網域 → 得到 public URL。
- 填入後端：`R2_ACCOUNT_ID`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`、`R2_BUCKET`、`R2_PUBLIC_URL`

## 4. Supabase Auth　[Phase 1 — admin 後台登入]
- 用途：後台身份驗證（JWT），省一週開發。也提供一個雲端 Postgres（本專案本地用 Docker，未必需要）。
- 申請：<https://supabase.com> → New Project。
- 取得：Project URL、anon key、JWT secret（Settings → API）。
- 填入後端：`SUPABASE_URL`、`SUPABASE_JWT_SECRET`
- 填入前端：`NEXT_PUBLIC_SUPABASE_URL`、`NEXT_PUBLIC_SUPABASE_ANON_KEY`

---

## 之後（Phase 2/3 或部署時）才需要
| 服務 | 用途 | 何時 |
|------|------|------|
| Replicate API | 渲染（flux-canny/depth-pro） | 渲染功能開發時 |
| Vertex AI Veo 3 | 三幀關鍵格動畫 | 動畫功能開發時 |
| Resend | Email 通知 | 通知功能開發時 |
| Vercel | 前端部署 | 上線時 |
| Railway / Fly.io | 後端部署 | 上線時 |
| Sentry / Axiom | 監控 / Log | 上線時 |
| Plausible | 分析 | 上線時 |

---

## 最小可開發組合
只想先把 Phase 1 骨幹跑起來看畫面：**不需任何 key**。
本地 DB 已就緒，後端 `uv run uvicorn app.main:app --reload`、前端 `npm run dev` 即可。
照片上傳需要 (3) R2；admin 登入需要 (4) Supabase；Line 對話需要 (1)(2)。
