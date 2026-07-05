# 設計誠信 Design Trust — 前台 / 後台 Web

Next.js 14（App Router）+ Tailwind CSS + shadcn/ui 風格元件 + @tanstack/react-query。
規格書見 `../design-trust-spec.docx` 第 2、7 節。

## 快速開始

```bash
npm install
cp .env.example .env.local       # 設定 NEXT_PUBLIC_API_URL（預設 http://localhost:8000）
npm run dev                       # → http://localhost:3000
```

## 頁面（規格書 7.2）

| 路由 | 說明 |
|------|------|
| `/` | 作品集首頁 — 三格並排（平面圖 / 渲染圖 / 完工照），同視角驗證 badge |
| `/track/[token]` | 業主追蹤頁 — 里程碑時間軸 + 建材清冊，token 即授權、不需登入 |
| `/admin/projects` | 案場列表 + 新增（自動帶入 9 個預設里程碑） |
| `/admin/projects/[id]` | 案場詳頁 — 里程碑打卡（觸發 Line 推播） |

## 注意

- 首頁 `/api/cases` 後端尚未實作，會自動回退到 `src/lib/sample-data.ts` 的樣本，方便先看版面。
- Admin 目前未接 Supabase Auth（規格書列為 Phase 1 P0）；正式上線前需加登入保護。
- 配色為「骨色調色系」，CSS 變數定義於 `src/app/globals.css`。
