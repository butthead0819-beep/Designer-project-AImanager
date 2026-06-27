"use client";

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

interface ConflictWith {
  with_project: string;
  overlap_start: string;
  overlap_end: string;
}
interface Bar {
  crew_name: string;
  category: string | null;
  date_start: string;
  date_end: string;
  status: string;
  conflict: boolean;
  conflict_with?: ConflictWith[];
}

const md = (s: string) => s.slice(5).replace("-", "/");
interface GProject {
  id: string;
  name: string;
  status: string;
  start_date: string | null;
  expected_end: string | null;
  designer: string | null;
  contractor: string | null;
  bars: Bar[];
}
interface Gantt {
  projects: GProject[];
}

// 工種排序(施工順序);未列出的排最後
const TRADE_ORDER = ["拆除", "水電", "泥作", "砌磚", "木作", "天花", "油漆", "磁磚", "系統", "傢具", "燈具", "衛浴", "驗收"];
// 案件色相(hue):每欄一個顏色
const HUES = [25, 205, 145, 280, 48, 330, 175];

const days = (a: string, b: string) =>
  Math.round((new Date(b).getTime() - new Date(a).getTime()) / 86400000) + 1;

function tradeRank(cat: string): number {
  const i = TRADE_ORDER.findIndex((t) => cat.includes(t));
  return i === -1 ? TRADE_ORDER.length : i;
}
// 完成度 → alpha(實色=完成)
function alphaOf(status: string): number {
  if (status === "done") return 1;
  if (status === "in_progress") return 0.55;
  return 0.25; // scheduled / 其他
}

export default function GanttMatrixPage() {
  const { data, isLoading } = useQuery({
    queryKey: ["gantt"],
    queryFn: () => apiGet<Gantt>("/api/gantt"),
    refetchInterval: 30000,
  });

  if (isLoading || !data) {
    return <main className="container py-10 text-muted-foreground">載入中…</main>;
  }

  const projects = data.projects;

  // 蒐集所有工種(列),依施工順序排
  const tradeSet = new Map<string, number>();
  for (const p of projects)
    for (const b of p.bars) {
      const c = b.category || "其他";
      if (!tradeSet.has(c)) tradeSet.set(c, tradeRank(c));
    }
  const trades = [...tradeSet.keys()].sort((a, b) => tradeSet.get(a)! - tradeSet.get(b)! || a.localeCompare(b));

  const maxDays = Math.max(1, ...projects.flatMap((p) => p.bars.map((b) => days(b.date_start, b.date_end))));

  // 每案 hue;每工種(列)明暗
  const hueOf = (pi: number) => HUES[pi % HUES.length];
  const lightOf = (ti: number) => 40 + (trades.length > 1 ? (ti * 28) / (trades.length - 1) : 0);

  // 取某案某工種的代表 bar(取耗時最長者)
  function cellBar(p: GProject, trade: string): Bar | null {
    const matches = p.bars.filter((b) => (b.category || "其他") === trade);
    if (!matches.length) return null;
    // 撞期優先,其次耗時最長
    return [...matches].sort(
      (a, b) =>
        Number(b.conflict) - Number(a.conflict) ||
        days(b.date_start, b.date_end) - days(a.date_start, a.date_end)
    )[0];
  }

  const cols = `120px repeat(${projects.length}, minmax(150px, 1fr))`;

  return (
    <main className="container space-y-4 py-10">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-bold">排程矩陣(案件 × 工種)</h1>
        <div className="text-xs text-muted-foreground">
          色相=案件　明暗=工種　高度=耗時天數　透明度=完成度　實色=完成　⚠=撞期
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border bg-card">
        <div style={{ display: "grid", gridTemplateColumns: cols }}>
          {/* 表頭:角落 + 各案(欄)放設計師 */}
          <div className="sticky left-0 z-10 border-b border-r bg-muted/50 p-2 text-xs font-medium">
            工種 ＼ 案件
          </div>
          {projects.map((p, pi) => (
            <div key={p.id} className="border-b border-r p-2">
              <div className="flex items-center gap-1.5">
                <span className="inline-block h-3 w-3 rounded-sm" style={{ background: `hsl(${hueOf(pi)} 55% 50%)` }} />
                <span className="truncate text-sm font-semibold">{p.name}</span>
              </div>
              <div className="mt-0.5 text-xs text-muted-foreground">設計師：{p.designer ?? "—"}</div>
            </div>
          ))}

          {/* 每列一個工種 */}
          {trades.map((trade, ti) => (
            <div key={trade} style={{ display: "contents" }}>
              <div className="sticky left-0 z-10 flex items-center border-b border-r bg-muted/30 p-2 text-xs font-medium">
                {trade}
              </div>
              {projects.map((p, pi) => {
                const b = cellBar(p, trade);
                return (
                  <div key={p.id} className="flex items-end border-b border-r p-1.5" style={{ minHeight: 112 }}>
                    {b && (
                      <div
                        className={"w-full overflow-hidden rounded px-1.5 py-1 text-[11px] leading-tight " +
                          (b.conflict ? "ring-2 ring-accent" : "")}
                        style={{
                          height: Math.max(b.conflict ? 84 : 40, 40 + (days(b.date_start, b.date_end) / maxDays) * 44),
                          background: `hsl(${hueOf(pi)} 55% ${lightOf(ti)}% / ${alphaOf(b.status)})`,
                          color: lightOf(ti) > 55 ? "#2b2620" : "#fff",
                        }}
                        title={`${b.crew_name} · ${b.category ?? ""} · ${b.date_start}~${b.date_end}(${days(b.date_start, b.date_end)}天)· ${b.status}${b.conflict ? " · 撞期!" : ""}`}
                      >
                        <div className="truncate font-medium">{b.conflict ? "⚠ " : ""}{b.crew_name}</div>
                        <div className="text-[10px] opacity-85">{md(b.date_start)}~{md(b.date_end)}</div>
                        {p.start_date && (
                          <div className="text-[10px] opacity-75">
                            距開工 {Math.max(0, Math.round((new Date(b.date_start).getTime() - new Date(p.start_date).getTime()) / 86400000))} 天
                          </div>
                        )}
                        {b.conflict && b.conflict_with?.[0] && (
                          <div className="mt-0.5 truncate rounded bg-accent px-1 text-[10px] font-medium text-accent-foreground">
                            與 {b.conflict_with[0].with_project}{b.conflict_with.length > 1 ? ` 等${b.conflict_with.length}案` : ""} 撞期 {md(b.conflict_with[0].overlap_start)}~{md(b.conflict_with[0].overlap_end)}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        透明度依工班狀態:實色=完成、半透明=進行中、最淡=未開始(尚未存真實完成%)。每 30 秒刷新。
      </p>
    </main>
  );
}
