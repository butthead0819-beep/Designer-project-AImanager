"use client";

import { use, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiDelete, apiGet, apiPatch, apiPost } from "@/lib/api";
import { Button } from "@/components/ui/button";

interface Assignment {
  id: string;
  crew_id: string | null;
  crew_name: string;
  category: string | null;
  date_start: string | null;
  date_end: string | null;
  status: string;
  actual_days: number | null;
  conflict: boolean;
  conflict_with?: { with_project: string; overlap_start: string; overlap_end: string }[];
}
interface Crew {
  id: string;
  name: string;
  category: string | null;
}

const STATUSES = [
  { v: "scheduled", t: "未開工" },
  { v: "in_progress", t: "進行中" },
  { v: "done", t: "已完成" },
];
const inputCls = "rounded-md border bg-background px-2 py-1 text-sm";

function Row({
  a,
  crews,
  onSaved,
}: {
  a: Assignment;
  crews: Crew[];
  onSaved: (conflict: boolean) => void;
}) {
  const qc = useQueryClient();
  const [f, setF] = useState({
    crew_name: a.crew_name,
    category: a.category ?? "",
    date_start: a.date_start ?? "",
    date_end: a.date_end ?? "",
    status: a.status,
    actual_days: a.actual_days?.toString() ?? "",
  });
  const planned =
    f.date_start && f.date_end
      ? Math.round((new Date(f.date_end).getTime() - new Date(f.date_start).getTime()) / 86400000) + 1
      : null;

  const save = useMutation({
    mutationFn: () =>
      apiPatch<Assignment>(`/api/crew-assignments/${a.id}`, {
        crew_name: f.crew_name,
        category: f.category || null,
        date_start: f.date_start || null,
        date_end: f.date_end || null,
        status: f.status,
        actual_days: f.actual_days === "" ? null : Number(f.actual_days),
      }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["assignments"] });
      onSaved(r.conflict);
    },
  });
  const del = useMutation({
    mutationFn: () => apiDelete(`/api/crew-assignments/${a.id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assignments"] }),
  });

  return (
    <tr className={a.conflict ? "bg-accent/5" : ""}>
      <td className="p-1.5">
        <input className={inputCls + " w-28"} list="crewlist" value={f.crew_name}
          onChange={(e) => setF({ ...f, crew_name: e.target.value })} />
      </td>
      <td className="p-1.5"><input className={inputCls + " w-20"} value={f.category}
        onChange={(e) => setF({ ...f, category: e.target.value })} /></td>
      <td className="p-1.5"><input type="date" className={inputCls} value={f.date_start}
        onChange={(e) => setF({ ...f, date_start: e.target.value })} /></td>
      <td className="p-1.5"><input type="date" className={inputCls} value={f.date_end}
        onChange={(e) => setF({ ...f, date_end: e.target.value })} /></td>
      <td className="p-1.5 text-center text-xs text-muted-foreground">{planned ?? "—"}</td>
      <td className="p-1.5">
        <select className={inputCls} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
          {STATUSES.map((s) => <option key={s.v} value={s.v}>{s.t}</option>)}
        </select>
      </td>
      <td className="p-1.5"><input type="number" min={0} className={inputCls + " w-16"} value={f.actual_days}
        onChange={(e) => setF({ ...f, actual_days: e.target.value })} /></td>
      <td className="p-1.5 text-xs">
        {a.conflict && a.conflict_with?.[0] && (
          <span className="text-accent" title={a.conflict_with.map((c) => `${c.with_project} ${c.overlap_start}~${c.overlap_end}`).join("; ")}>
            ⚠ 撞 {a.conflict_with[0].with_project}
          </span>
        )}
      </td>
      <td className="whitespace-nowrap p-1.5">
        <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>存</Button>
        <button className="ml-2 text-xs text-muted-foreground hover:text-accent" onClick={() => del.mutate()}>刪</button>
      </td>
    </tr>
  );
}

export default function SchedulePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const [msg, setMsg] = useState("");
  const { data: assigns } = useQuery({
    queryKey: ["assignments", id],
    queryFn: () => apiGet<Assignment[]>(`/api/projects/${id}/crew-assignments`),
  });
  const { data: crews } = useQuery({ queryKey: ["crews"], queryFn: () => apiGet<Crew[]>("/api/crews") });

  const [nf, setNf] = useState({ crew_name: "", category: "", date_start: "", date_end: "", status: "scheduled" });
  const add = useMutation({
    mutationFn: () =>
      apiPost<Assignment>(`/api/projects/${id}/crew-assignments`, {
        crew_name: nf.crew_name, category: nf.category || null,
        date_start: nf.date_start || null, date_end: nf.date_end || null, status: nf.status,
      }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["assignments"] });
      setNf({ crew_name: "", category: "", date_start: "", date_end: "", status: "scheduled" });
      setMsg(r.conflict ? "⚠ 新增的派工有撞期,已通知統包。" : "已新增。");
    },
  });

  return (
    <main className="container space-y-4 py-10">
      <h1 className="text-2xl font-bold">工班排程編輯</h1>
      <p className="text-sm text-muted-foreground">
        填實際施工天數即更新完成度;改日期會自動檢查撞期並通知統包。
      </p>
      {msg && <p className="text-sm text-accent">{msg}</p>}

      <datalist id="crewlist">
        {crews?.map((c) => <option key={c.id} value={c.name} />)}
      </datalist>

      <div className="overflow-x-auto rounded-lg border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/40 text-xs text-muted-foreground">
            <tr>
              <th className="p-2 text-left">工班</th><th className="p-2 text-left">工種</th>
              <th className="p-2 text-left">開始</th><th className="p-2 text-left">結束</th>
              <th className="p-2">預計天</th><th className="p-2 text-left">狀態</th>
              <th className="p-2">實際天</th><th className="p-2 text-left">撞期</th><th className="p-2"></th>
            </tr>
          </thead>
          <tbody>
            {assigns?.map((a) => (
              <Row key={a.id} a={a} crews={crews ?? []} onSaved={(c) => setMsg(c ? "⚠ 此派工撞期,已通知統包。" : "已儲存。")} />
            ))}
          </tbody>
          <tfoot className="border-t bg-secondary/20">
            <tr>
              <td className="p-1.5"><input className={inputCls + " w-28"} list="crewlist" placeholder="工班名" value={nf.crew_name}
                onChange={(e) => setNf({ ...nf, crew_name: e.target.value })} /></td>
              <td className="p-1.5"><input className={inputCls + " w-20"} placeholder="工種" value={nf.category}
                onChange={(e) => setNf({ ...nf, category: e.target.value })} /></td>
              <td className="p-1.5"><input type="date" className={inputCls} value={nf.date_start}
                onChange={(e) => setNf({ ...nf, date_start: e.target.value })} /></td>
              <td className="p-1.5"><input type="date" className={inputCls} value={nf.date_end}
                onChange={(e) => setNf({ ...nf, date_end: e.target.value })} /></td>
              <td colSpan={3}></td>
              <td colSpan={2} className="p-1.5">
                <Button size="sm" onClick={() => add.mutate()} disabled={!nf.crew_name || add.isPending}>+ 新增派工</Button>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
    </main>
  );
}
