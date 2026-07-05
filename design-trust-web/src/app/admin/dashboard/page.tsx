"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { apiGet, apiPost } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface Crew {
  crew_name: string;
  category: string | null;
  date_start: string | null;
  date_end: string | null;
  status: string;
}
interface Project {
  id: string;
  name: string;
  status: string;
  expected_end: string | null;
  designer: string | null;
  contractor: string | null;
  progress: { done: number; total: number; pct: number };
  completion_pct: number;
  schedule_status: "ahead" | "on_track" | "behind";
  variance_pct: number;
  next_milestone: { name: string; planned_date: string | null } | null;
  overdue: { name: string; planned_date: string; days_overdue: number }[];
  this_week_crews: Crew[];
  pending_reports: number;
}
interface Conflict {
  crew_name: string;
  overlap_start: string;
  overlap_end: string;
  assignments: { project_name: string; category: string | null; date_start: string; date_end: string }[];
}
interface Dashboard {
  summary: { active: number; overdue_projects: number; pending_reports: number; conflicts: number };
  projects: Project[];
  conflicts: Conflict[];
}

function Stat({ label, value, alert }: { label: string; value: number; alert?: boolean }) {
  return (
    <Card>
      <CardContent className="p-5">
        <div className={"text-3xl font-bold " + (alert && value > 0 ? "text-accent" : "")}>{value}</div>
        <div className="mt-1 text-sm text-muted-foreground">{label}</div>
      </CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const { data, isLoading } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => apiGet<Dashboard>("/api/dashboard"),
    refetchInterval: 30000,
  });
  const [notifyMsg, setNotifyMsg] = useState("");
  const notify = useMutation({
    mutationFn: () => apiPost<{ conflicts: number; notified: number }>("/api/notify-conflicts", {}),
    onSuccess: (r) =>
      setNotifyMsg(
        r.notified > 0
          ? `已通知 ${r.notified} 位統包。`
          : "目前沒有已綁定 Line 的統包可通知(請先綁定統包)。"
      ),
  });

  const [remindMsg, setRemindMsg] = useState("");
  const remind = useMutation({
    mutationFn: () =>
      apiPost<{ total: number; sent: number; by_kind: { overdue: number; conflict: number; dispatch: number } }>(
        "/api/run-reminders",
        {}
      ),
    onSuccess: (r) =>
      setRemindMsg(
        `產生 ${r.total} 則提醒(逾期${r.by_kind.overdue}/撞期${r.by_kind.conflict}/隔天派工${r.by_kind.dispatch}),` +
          (r.sent > 0 ? `已實送 ${r.sent} 則。` : "實送 0(收件人尚未綁定 Line)。")
      ),
  });

  if (isLoading || !data) {
    return <main className="container py-10 text-muted-foreground">載入中…</main>;
  }

  return (
    <main className="container space-y-8 py-10">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-bold">營運總覽</h1>
        <div className="text-right">
          <Button size="sm" variant="outline" onClick={() => remind.mutate()} disabled={remind.isPending}>
            立即發送今日提醒
          </Button>
          {remindMsg && <p className="mt-1 max-w-xs text-xs text-muted-foreground">{remindMsg}</p>}
        </div>
      </div>
      <p className="text-xs text-muted-foreground">每日 08:00 自動發送逾期 / 撞期 / 隔天派工提醒到 Line。</p>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="進行中案場" value={data.summary.active} />
        <Stat label="有逾期的案" value={data.summary.overdue_projects} alert />
        <a href="/admin/review" className="block transition hover:opacity-80" title="前往驗證佇列">
          <Stat label="待驗證回報" value={data.summary.pending_reports} alert />
        </a>
        <Stat label="工班撞期" value={data.summary.conflicts} alert />
      </div>

      {/* 各案卡片 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {data.projects.map((p) => (
          <Card key={p.id}>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle className="text-base">{p.name}</CardTitle>
                {(() => {
                  const m = {
                    ahead: { t: `超前 ${p.variance_pct}%`, c: "bg-emerald-100 text-emerald-700" },
                    on_track: { t: "符合進度", c: "bg-muted text-muted-foreground" },
                    behind: { t: `落後 ${Math.abs(p.variance_pct)}%`, c: "bg-accent/15 text-accent" },
                  }[p.schedule_status];
                  return <span className={"rounded-full px-2 py-0.5 text-xs font-medium " + m.c}>{m.t}</span>;
                })()}
              </div>
              <div className="text-xs text-muted-foreground">
                設計師：{p.designer ?? "—"}　統包：{p.contractor ?? "—"}
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              {/* 完成度(依施工日數)*/}
              <div>
                <div className="mb-1 flex justify-between text-xs text-muted-foreground">
                  <span>完成度(業主視角)</span>
                  <span>{p.completion_pct}%　·　里程碑 {p.progress.done}/{p.progress.total}</span>
                </div>
                <div className="h-2 w-full rounded-full bg-muted">
                  <div className="h-2 rounded-full bg-primary" style={{ width: `${p.completion_pct}%` }} />
                </div>
              </div>

              <div className="text-sm">
                下一步：{p.next_milestone ? (
                  <span className="font-medium">
                    {p.next_milestone.name}
                    {p.next_milestone.planned_date && (
                      <span className="text-muted-foreground">（預計 {p.next_milestone.planned_date}）</span>
                    )}
                  </span>
                ) : <span className="text-muted-foreground">已完工</span>}
              </div>

              {p.overdue.length > 0 && (
                <div className="rounded-md bg-accent/10 p-2 text-sm text-accent">
                  ⚠ 逾期 {p.overdue.length} 項：
                  {p.overdue.map((o) => `${o.name}(${o.days_overdue}天)`).join("、")}
                </div>
              )}

              {p.pending_reports > 0 && (
                <Badge variant="accent">待驗證回報 {p.pending_reports}</Badge>
              )}

              <div className="text-xs text-muted-foreground">
                本週工班：
                {p.this_week_crews.length === 0 ? "無" :
                  p.this_week_crews.map((c) => `${c.crew_name}(${c.category ?? ""} ${c.date_start}~${c.date_end})`).join("、")}
              </div>

              <a href={`/admin/projects/${p.id}/schedule`} className="inline-block text-xs font-medium text-primary hover:underline">
                編輯排程 / 填實際天數 →
              </a>
            </CardContent>
          </Card>
        ))}
      </div>

      {/* 工班撞期 */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="text-base">工班撞期警示</CardTitle>
            {data.conflicts.length > 0 && (
              <Button size="sm" onClick={() => notify.mutate()} disabled={notify.isPending}>
                通知統包調整
              </Button>
            )}
          </div>
          {notifyMsg && <p className="text-xs text-muted-foreground">{notifyMsg}</p>}
        </CardHeader>
        <CardContent>
          {data.conflicts.length === 0 ? (
            <p className="text-sm text-muted-foreground">目前無工班撞期 ✅</p>
          ) : (
            <ul className="space-y-2">
              {data.conflicts.map((c, i) => (
                <li key={i} className="rounded-md border border-accent/40 bg-accent/5 p-3 text-sm">
                  <span className="font-medium text-accent">⚠ {c.crew_name}</span>
                  {" "}在 {c.overlap_start}~{c.overlap_end} 撞期：
                  <div className="mt-1 text-muted-foreground">
                    {c.assignments.map((a, j) => (
                      <div key={j}>• {a.project_name}（{a.category} {a.date_start}~{a.date_end}）</div>
                    ))}
                  </div>
                  <div className="mt-1 text-xs text-accent">建議:改派其他工班,或調整其中一案的日期錯開。</div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
