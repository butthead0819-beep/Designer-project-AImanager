# 規格:多案件營運管理(就緒度 Review + Dashboard / 排程 / 提醒)

狀態:Review 完成,A/B/C 進行中　撰寫:2026-06-27

## 背景

平台要支撐**多案件同時進行**,核心需求:① 設計師接案壓完成日期 ② 統包調度工種及完成日期 ③ 多排程追蹤提醒 ④ 後台 dashboard。本文先盤點就緒度,再定義最先做的 A+B+C。

## 就緒度盤點(2026-06-27)

資料層已是多案件就緒(全部掛 `project_id`);缺的是「營運層」。

| 能力 | 已有 | 關鍵缺口 | 就緒度 |
|---|---|---|---|
| 1 設計師接案壓完成日期 | `Project.expected_end`、`Milestone.planned_date`;StaffMember(designer) | 設計師↔案場無歸屬;無壓日期 UI;建案帶的 9 里程碑無日期 | ~30% |
| 2 統包調度工種及完成日期 | `CrewAssignment`(工種/起迄/狀態)+ `Crew` | 無排程 UI(只能 seed/API);**無衝突偵測**(同工班同日多案) | ~35% |
| 3 多排程追蹤提醒 | `line_push` 管道可用;milestone planned/actual | **無排程引擎/背景工作**(Redis 未用;push_notify 5 觸發仍是 log 樁);無逾期偵測 | ~15% |
| 4 後台 dashboard | `/admin/projects`、專案詳頁、`/admin/cases` | 無跨案總覽;無排程板;無驗證佇列;無登入 | ~25% |

### 多案件並行需補的 6 塊地基

1. 人員↔案場歸屬(StaffProjectRole)
2. 排程編輯 UI(欄位都在,缺畫面)
3. 衝突偵測(工班撞期)
4. 排程引擎 + 提醒規則(APScheduler;接 line_push)
5. 跨案總覽 dashboard(前端)
6. 登入(Supabase)

### 開發順序

A 人員歸屬 → B 跨案 dashboard → C 衝突偵測 →(本批)→ E 提醒引擎 → D 排程編輯 UI → F Supabase 登入。
A/B/C/E 不需任何帳號;D 建議配登入;F 需 Supabase。

---

## 本批範圍:A + B + C(不需帳號)

### A. 人員↔案場歸屬

```python
# 新表:ProjectStaff(誰是這案的設計師/統包)
class ProjectStaff(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "project_staff"
    project_id: FK(projects, CASCADE) index
    staff_id: FK(staff_members, CASCADE) index
    role: Enum(designer|contractor)
    # UniqueConstraint(project_id, staff_id, role)
```
API:`POST /api/projects/{id}/staff {staff_id, role}`、`GET /api/projects/{id}/staff`、`DELETE`。

### B. 跨案總覽 Dashboard

`GET /api/dashboard` 回所有案的彙總,供後台一眼掌握:

```jsonc
{
  "summary": { "active": 3, "overdue_projects": 1, "pending_reports": 2, "conflicts": 1 },
  "projects": [{
    "id","name","status","expected_end","actual_end",
    "designer": "name|null", "contractor": "name|null",
    "progress": { "done": 3, "total": 9, "pct": 33 },
    "next_milestone": { "name":"泥作/砌磚", "planned_date":"2026-06-30" } | null,
    "overdue": [{ "name","planned_date","days_overdue" }],   // planned_date<今天 且未完成
    "this_week_crews": [{ "crew_name","category","date_start","date_end","status" }],
    "pending_reports": 1                                       // 待驗證 CrewReport 數
  }],
  "conflicts": [ /* 見 C */ ]
}
```
計算:progress=已完成/總里程碑;next=最早未完成且有 planned_date;overdue=planned_date<今天且 actual_date 為空;this_week=CrewAssignment 與本週重疊;pending_reports=該案 status=pending_review 的 CrewReport。

### C. 衝突偵測(工班撞期)

同一 `crew_id` 在**日期區間重疊**的多筆 CrewAssignment(跨案最關鍵)即為衝突:

```jsonc
"conflicts": [{
  "crew_id","crew_name",
  "overlap_start","overlap_end",
  "assignments": [
    { "project_name","category","date_start","date_end","status" },
    { "project_name","category","date_start","date_end","status" }
  ]
}]
```
演算法:取所有有 crew_id 的 CrewAssignment,依 crew 分組,組內兩兩比對日期區間重疊(`a.start<=b.end and b.start<=a.end`),不同 assignment 即記一筆。掛在 dashboard `conflicts` + summary.conflicts。

### 前端

`/admin/dashboard`:頂部四個數字(進行中/逾期案/待驗證/撞期);各案一張卡(進度條、下一里程碑、逾期紅標、本週工班、設計師/統包、待驗證數);底部「工班撞期」警示區。

### 驗收

1. 指派設計師/統包到案 → dashboard 顯示對應姓名。
2. 有逾期里程碑的案在 dashboard 標紅並列出逾期項。
3. 進度% = 已完成里程碑/總數,正確。
4. 同工班排在重疊日期的兩案 → conflicts 出現該筆,summary.conflicts 計數正確。
5. 待驗證 CrewReport 數正確顯示。
6. 多案並存時,dashboard 一次列出全部,不需逐案點。

### 不在本批

排程編輯 UI(D)、提醒引擎(E)、登入(F)。Dashboard 本批為唯讀彙總;寫入(壓日期/排工)留 D。

> 注意:本批 dashboard 在未上線登入(F)前,公開前台網址可直接開 `/admin/dashboard` 看到營運資料。Demo 階段可接受,正式上線前需 F。
