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
  // 主排程:該工種耗時最長者(日期連貫,空檔才正確)
  function cellBar(p: GProject, trade: string): Bar | null {
    const matches = p.bars.filter((b) => (b.category || "其他") === trade);
    if (!matches.length) return null;
    return [...matches].sort((a, b) => days(b.date_start, b.date_end) - days(a.date_start, a.date_end))[0];
  }
  // 該工種是否有撞期工班(可能不是主排程那個)
  function cellConflict(p: GProject, trade: string): ConflictWith[] | null {
    const c = p.bars.find((b) => (b.category || "其他") === trade && b.conflict && b.conflict_with?.length);
    return c?.conflict_with ?? null;
  }

  // 每案相鄰工種間的空檔(idle 天數):key = 上方工種的列索引 → {標籤, 提示}
  const gapInfo: Record<string, Record<number, { label: string; title: string }>> = {};
  for (const p of projects) {
    const present = trades
      .map((t, ti) => ({ ti, bar: cellBar(p, t) }))
      .filter((x) => x.bar) as { ti: number; bar: Bar }[];
    const m: Record<number, { label: string; title: string }> = {};
    for (let k = 0; k < present.length - 1; k++) {
      const prev = present[k].bar;
      const next = present[k + 1].bar;
      const gap = Math.round((new Date(next.date_start).getTime() - new Date(prev.date_end).getTime()) / 86400000) - 1;
      if (gap > 0) {
        const gs = new Date(prev.date_end);
        gs.setDate(gs.getDate() + 1);
        const upTrade = trades[present[k].ti];
        const downTrade = trades[present[k + 1].ti];
        m[present[k].ti] = {
          label: `${gs.getMonth() + 1}/${gs.getDate()}+${gap}天`,
          title: `${upTrade}（${prev.crew_name}）收尾 ${md(prev.date_end)} → ${downTrade}（${next.crew_name}）進場 ${md(next.date_start)}，中間空檔 ${gap} 天`,
        };
      }
    }
    gapInfo[p.id] = m;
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
                const cw = cellConflict(p, trade);
                return (
                  <div key={p.id} className="relative flex items-end border-b border-r p-1.5" style={{ minHeight: 112 }}>
                    {b && gapInfo[p.id][ti] && (
                      <div
                        className="absolute bottom-0 left-1/2 z-20 -translate-x-1/2 translate-y-1/2 cursor-help whitespace-nowrap rounded border border-sky-300 bg-sky-200/85 px-1.5 py-0.5 text-[10px] text-sky-900"
                        title={gapInfo[p.id][ti].title}
                      >
                        空檔 {gapInfo[p.id][ti].label}
                      </div>
                    )}
                    {b && (
                      <div
                        className={"w-full overflow-hidden rounded px-1.5 py-1 text-[11px] leading-tight " +
                          (cw ? "ring-2 ring-accent" : "")}
                        style={{
                          height: Math.max(cw ? 84 : 40, 40 + (days(b.date_start, b.date_end) / maxDays) * 44),
                          background: `hsl(${hueOf(pi)} 55% ${lightOf(ti)}% / ${alphaOf(b.status)})`,
                          color: lightOf(ti) > 55 ? "#2b2620" : "#fff",
                        }}
                        title={`${b.crew_name} · ${b.category ?? ""} · ${b.date_start}~${b.date_end}(${days(b.date_start, b.date_end)}天)· ${b.status}`}
                      >
                        <div className="truncate font-medium">{cw ? "⚠ " : ""}{b.crew_name}</div>
                        <div className="text-[10px] opacity-85">{md(b.date_start)}~{md(b.date_end)}</div>
                        {p.start_date && (
                          <div className="text-[10px] opacity-75">
                            距開工 {Math.max(0, Math.round((new Date(b.date_start).getTime() - new Date(p.start_date).getTime()) / 86400000))} 天
                          </div>
                        )}
                        {cw?.[0] && (
                          <div className="mt-0.5 truncate rounded bg-accent px-1 text-[10px] font-medium text-accent-foreground">
                            與 {cw[0].with_project}{cw.length > 1 ? ` 等${cw.length}案` : ""} 撞期 {md(cw[0].overlap_start)}~{md(cw[0].overlap_end)}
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
