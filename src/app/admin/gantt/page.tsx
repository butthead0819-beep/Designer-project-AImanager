"use client";

import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";

interface Bar {
  crew_name: string;
  category: string | null;
  date_start: string;
  date_end: string;
  status: string;
  conflict: boolean;
}
interface Marker {
  name: string;
  planned_date: string;
  done: boolean;
}
interface GProject {
  id: string;
  name: string;
  status: string;
  bars: Bar[];
  milestones: Marker[];
}
interface Gantt {
  start: string;
  end: string;
  today: string;
  projects: GProject[];
}

const PX_PER_DAY = 9;
const LABEL_W = 150;

const d = (s: string) => new Date(s + "T00:00:00");
const days = (a: Date, b: Date) => Math.round((b.getTime() - a.getTime()) / 86400000);

function monthTicks(start: Date, end: Date) {
  const ticks: { x: number; label: string }[] = [];
  const cur = new Date(start.getFullYear(), start.getMonth(), 1);
  while (cur <= end) {
    ticks.push({ x: days(start, cur) * PX_PER_DAY, label: `${cur.getFullYear()}/${cur.getMonth() + 1}` });
    cur.setMonth(cur.getMonth() + 1);
  }
  return ticks;
}

export default function GanttPage() {
  const { data, isLoading } = useQuery({
    queryKey: ["gantt"],
    queryFn: () => apiGet<Gantt>("/api/gantt"),
    refetchInterval: 30000,
  });

  if (isLoading || !data) {
    return <main className="container py-10 text-muted-foreground">載入中…</main>;
  }

  const start = d(data.start);
  const end = d(data.end);
  const span = days(start, end) + 1;
  const trackW = span * PX_PER_DAY;
  const todayX = days(start, d(data.today)) * PX_PER_DAY;
  const ticks = monthTicks(start, end);

  const Track = ({ children }: { children: React.ReactNode }) => (
    <div className="relative" style={{ width: trackW, minHeight: 1 }}>
      {/* 今天線 */}
      <div className="absolute top-0 bottom-0 z-10 w-px bg-accent" style={{ left: todayX }} />
      {children}
    </div>
  );

  return (
    <main className="container space-y-4 py-10">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-bold">排程甘特圖</h1>
        <div className="text-xs text-muted-foreground">
          <span className="mr-3">▮ 工班</span>
          <span className="mr-3 text-accent">▮ 撞期</span>
          <span className="mr-3">◆ 里程碑</span>
          <span className="text-accent">│ 今天</span>
        </div>
      </div>

      <div className="overflow-x-auto rounded-lg border bg-card">
        <div style={{ width: LABEL_W + trackW }}>
          {/* 月份刻度 */}
          <div className="flex border-b bg-muted/40">
            <div style={{ width: LABEL_W }} className="flex-none border-r px-3 py-2 text-xs font-medium">
              案場 / 工班
            </div>
            <div className="relative" style={{ width: trackW }}>
              {ticks.map((t, i) => (
                <div key={i} className="absolute top-0 border-l border-border/60 py-2 pl-1 text-xs text-muted-foreground"
                     style={{ left: t.x }}>
                  {t.label}
                </div>
              ))}
              <div className="py-2 text-xs">&nbsp;</div>
            </div>
          </div>

          {/* 每案 */}
          {data.projects.map((p) => (
            <div key={p.id} className="border-b last:border-0">
              {/* 案名 + 里程碑列 */}
              <div className="flex items-stretch bg-secondary/30">
                <div style={{ width: LABEL_W }} className="flex-none border-r px-3 py-2 text-sm font-semibold">
                  {p.name}
                </div>
                <Track>
                  <div className="relative h-8">
                    {p.milestones.map((m, i) => {
                      const x = days(start, d(m.planned_date)) * PX_PER_DAY;
                      return (
                        <div key={i} className="group absolute top-1/2 -translate-y-1/2" style={{ left: x - 5 }}>
                          <div className={"h-2.5 w-2.5 rotate-45 border " + (m.done ? "bg-primary border-primary" : "bg-card border-muted-foreground")} />
                          <div className="pointer-events-none absolute bottom-4 left-1/2 z-20 hidden -translate-x-1/2 whitespace-nowrap rounded bg-foreground px-1.5 py-0.5 text-[10px] text-background group-hover:block">
                            {m.name}（{m.planned_date}）
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </Track>
              </div>

              {/* 工班長條 */}
              {p.bars.length === 0 && (
                <div className="flex">
                  <div style={{ width: LABEL_W }} className="flex-none border-r px-3 py-2 text-xs text-muted-foreground">
                    （尚無排程)
                  </div>
                  <Track><div className="h-9" /></Track>
                </div>
              )}
              {p.bars.map((b, i) => {
                const left = days(start, d(b.date_start)) * PX_PER_DAY;
                const width = (days(d(b.date_start), d(b.date_end)) + 1) * PX_PER_DAY;
                return (
                  <div key={i} className="flex items-center">
                    <div style={{ width: LABEL_W }} className="flex-none truncate border-r px-3 py-1.5 text-xs">
                      {b.crew_name}
                      {b.category && <span className="text-muted-foreground"> · {b.category}</span>}
                    </div>
                    <Track>
                      <div className="relative h-9">
                        <div
                          className={"group absolute top-1/2 flex h-5 -translate-y-1/2 items-center overflow-hidden rounded px-2 text-[11px] text-primary-foreground " +
                            (b.conflict ? "bg-accent" : "bg-primary/85")}
                          style={{ left, width: Math.max(width, 6) }}
                          title={`${b.crew_name} ${b.date_start}~${b.date_end}${b.conflict ? "（撞期!）" : ""}`}
                        >
                          <span className="truncate">{b.conflict ? "⚠ " : ""}{b.date_start.slice(5)}~{b.date_end.slice(5)}</span>
                        </div>
                      </div>
                    </Track>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <p className="text-xs text-muted-foreground">橫向可捲動。每 30 秒自動刷新。</p>
    </main>
  );
}
