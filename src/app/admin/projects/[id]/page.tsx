"use client";

import { use, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  apiDelete,
  apiGet,
  apiPatch,
  apiPost,
  apiUpload,
  type ChangeOrder,
  type Me,
  type Milestone,
  type Payment,
  type PunchItem,
  type PunchSeverity,
  type PunchStatus,
} from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

const inputCls = "rounded-md border bg-background px-2 py-1 text-sm";
const ntd = (n: number) => `NT$${Math.round(n).toLocaleString()}`;

type TabKey = "milestones" | "change_orders" | "payments" | "punch";
const TABS: { key: TabKey; label: string }[] = [
  { key: "milestones", label: "里程碑 / 照片" },
  { key: "change_orders", label: "變更單" },
  { key: "payments", label: "請款 / 收款" },
  { key: "punch", label: "缺失 / 驗收" },
];

export default function ProjectDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [tab, setTab] = useState<TabKey>("milestones");
  const { data: me } = useQuery({ queryKey: ["me"], queryFn: () => apiGet<Me>("/api/me") });
  const canFinance = me?.role === "contractor"; // 設計師唯讀；demo 視為 contractor

  return (
    <main className="container max-w-4xl py-10 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">案場詳情</h1>
        <div className="flex items-center gap-3 text-sm">
          <Link href={`/admin/projects/${id}/schedule`} className="text-primary underline">
            排程編輯
          </Link>
          {me && (
            <span className="text-muted-foreground">
              {me.name ?? me.email ?? "demo"}（
              {me.role === "contractor" ? "統包" : me.role === "designer" ? "設計師" : "—"}）
            </span>
          )}
        </div>
      </div>

      <div className="flex gap-1 border-b">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={
              "px-3 py-2 text-sm font-medium -mb-px border-b-2 " +
              (tab === t.key
                ? "border-primary text-primary"
                : "border-transparent text-muted-foreground hover:text-foreground")
            }
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "milestones" && <MilestonesTab id={id} />}
      {tab === "change_orders" && <ChangeOrdersTab id={id} canFinance={canFinance} />}
      {tab === "payments" && <PaymentsTab id={id} canFinance={canFinance} />}
      {tab === "punch" && <PunchTab id={id} />}
    </main>
  );
}

/* ---------- 里程碑 + 照片上傳 ---------- */
function MilestonesTab({ id }: { id: string }) {
  const qc = useQueryClient();
  const key = ["admin", "milestones", id];
  const { data: milestones } = useQuery({
    queryKey: key,
    queryFn: () => apiGet<Milestone[]>(`/api/projects/${id}/milestones`),
  });
  const complete = useMutation({
    mutationFn: (mid: string) => apiPost(`/api/projects/${id}/milestones/${mid}/complete`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
  const upload = useMutation({
    mutationFn: ({ mid, file }: { mid: string; file: File }) =>
      apiUpload<Milestone>(`/api/projects/${id}/milestones/${mid}/photos`, file),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>里程碑打卡</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {milestones?.map((m) => {
          const done = !!m.actual_date;
          return (
            <div key={m.id} className="rounded-md border p-3 space-y-2">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="font-medium">{m.name}</p>
                  <p className="text-xs text-muted-foreground">
                    {done
                      ? `完成於 ${m.actual_date}`
                      : m.planned_date
                        ? `預計 ${m.planned_date}`
                        : "待排程"}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <label className="cursor-pointer rounded-md border px-2 py-1 text-xs hover:bg-secondary">
                    上傳照片
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) upload.mutate({ mid: m.id, file });
                        e.target.value = "";
                      }}
                    />
                  </label>
                  {done ? (
                    <Badge variant="accent">✓ 已完成</Badge>
                  ) : (
                    <Button size="sm" onClick={() => complete.mutate(m.id)} disabled={complete.isPending}>
                      完成打卡（推播業主）
                    </Button>
                  )}
                </div>
              </div>
              {m.photos.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {m.photos.map((url) => (
                    <a key={url} href={url} target="_blank" rel="noreferrer">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={url} alt="現場照" className="h-16 w-16 rounded object-cover border" />
                    </a>
                  ))}
                </div>
              )}
            </div>
          );
        })}
        {upload.isPending && <p className="text-xs text-muted-foreground">上傳中…</p>}
      </CardContent>
    </Card>
  );
}

/* ---------- 變更單 ---------- */
const CO_STATUS: Record<string, string> = {
  draft: "草稿",
  pending_client: "待業主確認",
  approved: "已核准",
  executed: "已執行",
  rejected: "已退回",
};
function ChangeOrdersTab({ id, canFinance }: { id: string; canFinance: boolean }) {
  const qc = useQueryClient();
  const key = ["admin", "change-orders", id];
  const base = `/api/projects/${id}/costs/change-orders`;
  const { data } = useQuery({ queryKey: key, queryFn: () => apiGet<ChangeOrder[]>(base) });
  const [f, setF] = useState({ title: "", amount: "", reason: "", diagram_url: "" });
  const inval = () => qc.invalidateQueries({ queryKey: key });

  const create = useMutation({
    mutationFn: () =>
      apiPost(base, {
        title: f.title,
        amount: Number(f.amount) || 0,
        reason: f.reason || null,
        diagram_url: f.diagram_url || null,
      }),
    onSuccess: () => {
      setF({ title: "", amount: "", reason: "", diagram_url: "" });
      inval();
    },
  });
  const act = useMutation({
    mutationFn: ({ oid, action }: { oid: string; action: "send" | "approve" }) =>
      apiPost(`${base}/${oid}/${action}`, {}),
    onSuccess: inval,
  });
  const uploadDiagram = useMutation({
    mutationFn: (file: File) => apiUpload("/api/uploads?folder=change-orders", file),
    onSuccess: (r) => setF((s) => ({ ...s, diagram_url: r.url })),
  });

  return (
    <div className="space-y-4">
      {canFinance && (
        <Card>
          <CardHeader>
            <CardTitle>新增變更單</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <div className="flex flex-wrap gap-2">
              <input
                className={inputCls + " flex-1 min-w-40"}
                placeholder="項目（如：主臥加做造型天花）"
                value={f.title}
                onChange={(e) => setF({ ...f, title: e.target.value })}
              />
              <input
                className={inputCls + " w-32"}
                type="number"
                placeholder="金額"
                value={f.amount}
                onChange={(e) => setF({ ...f, amount: e.target.value })}
              />
            </div>
            <textarea
              className={inputCls + " w-full"}
              rows={2}
              placeholder="原因 / 說明"
              value={f.reason}
              onChange={(e) => setF({ ...f, reason: e.target.value })}
            />
            <div className="flex items-center gap-2">
              <label className="cursor-pointer rounded-md border px-2 py-1 text-xs hover:bg-secondary">
                上傳圖示
                <input
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) uploadDiagram.mutate(file);
                    e.target.value = "";
                  }}
                />
              </label>
              {f.diagram_url && <span className="text-xs text-accent">已附圖 ✓</span>}
              <Button
                size="sm"
                className="ml-auto"
                disabled={!f.title || create.isPending}
                onClick={() => create.mutate()}
              >
                建立（草稿）
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>變更單列表</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {data?.length === 0 && <p className="text-sm text-muted-foreground">尚無變更單。</p>}
          {data?.map((o) => (
            <div key={o.id} className="flex items-center justify-between gap-3 rounded-md border p-3">
              <div>
                <p className="font-medium">
                  {o.title} <span className="text-muted-foreground">{ntd(o.amount)}</span>
                </p>
                {o.reason && <p className="text-xs text-muted-foreground">{o.reason}</p>}
                {o.diagram_url && (
                  <a
                    href={o.diagram_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-xs text-primary underline"
                  >
                    查看圖示
                  </a>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Badge
                  variant={
                    o.status === "approved" || o.status === "executed"
                      ? "accent"
                      : o.status === "rejected"
                        ? "outline"
                        : "secondary"
                  }
                >
                  {CO_STATUS[o.status]}
                </Badge>
                {canFinance && o.status === "draft" && (
                  <Button size="sm" variant="outline" onClick={() => act.mutate({ oid: o.id, action: "send" })}>
                    送出給業主
                  </Button>
                )}
                {canFinance && o.status === "pending_client" && (
                  <Button size="sm" onClick={() => act.mutate({ oid: o.id, action: "approve" })}>
                    代核准
                  </Button>
                )}
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

/* ---------- 請款 / 收款 ---------- */
const PAY_STATUS: Record<string, string> = { pending: "草稿", issued: "已請款", paid: "已收款" };
function PaymentsTab({ id, canFinance }: { id: string; canFinance: boolean }) {
  const qc = useQueryClient();
  const key = ["admin", "payments", id];
  const base = `/api/projects/${id}/costs/payments`;
  const { data } = useQuery({ queryKey: key, queryFn: () => apiGet<Payment[]>(base) });
  const [f, setF] = useState({ phase: "", amount: "", due_date: "" });
  const inval = () => qc.invalidateQueries({ queryKey: key });

  const create = useMutation({
    mutationFn: () =>
      apiPost(base, { phase: f.phase, amount: Number(f.amount) || 0, due_date: f.due_date || null }),
    onSuccess: () => {
      setF({ phase: "", amount: "", due_date: "" });
      inval();
    },
  });
  const setStatus = useMutation({
    mutationFn: ({ pid, status }: { pid: string; status: string }) =>
      apiPatch(`${base}/${pid}`, { status }),
    onSuccess: inval,
  });
  const del = useMutation({ mutationFn: (pid: string) => apiDelete(`${base}/${pid}`), onSuccess: inval });

  const total = data?.reduce((s, p) => s + Number(p.amount), 0) ?? 0;
  const paid = data?.filter((p) => p.status === "paid").reduce((s, p) => s + Number(p.amount), 0) ?? 0;

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="p-4 flex gap-6 text-sm">
          <div>
            <span className="text-muted-foreground">總期款 </span>
            <b>{ntd(total)}</b>
          </div>
          <div>
            <span className="text-muted-foreground">已收 </span>
            <b className="text-accent">{ntd(paid)}</b>
          </div>
          <div>
            <span className="text-muted-foreground">未收 </span>
            <b>{ntd(total - paid)}</b>
          </div>
        </CardContent>
      </Card>

      {canFinance && (
        <Card>
          <CardHeader>
            <CardTitle>新增期款</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            <input
              className={inputCls + " flex-1 min-w-32"}
              placeholder="期別（頭期/二期/尾款）"
              value={f.phase}
              onChange={(e) => setF({ ...f, phase: e.target.value })}
            />
            <input
              className={inputCls + " w-32"}
              type="number"
              placeholder="金額"
              value={f.amount}
              onChange={(e) => setF({ ...f, amount: e.target.value })}
            />
            <input
              className={inputCls + " w-40"}
              type="date"
              value={f.due_date}
              onChange={(e) => setF({ ...f, due_date: e.target.value })}
            />
            <Button size="sm" disabled={!f.phase || create.isPending} onClick={() => create.mutate()}>
              新增
            </Button>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>期款明細</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {data?.length === 0 && <p className="text-sm text-muted-foreground">尚無期款。</p>}
          {data?.map((p) => (
            <div key={p.id} className="flex items-center justify-between gap-3 rounded-md border p-3">
              <div>
                <p className="font-medium">
                  {p.phase} <span className="text-muted-foreground">{ntd(p.amount)}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  {p.due_date ? `應付 ${p.due_date}` : "未定到期"}
                  {p.issued_date ? ` · 請款 ${p.issued_date}` : ""}
                  {p.paid_date ? ` · 收款 ${p.paid_date}` : ""}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Badge variant={p.status === "paid" ? "accent" : p.status === "issued" ? "secondary" : "outline"}>
                  {PAY_STATUS[p.status]}
                </Badge>
                {canFinance && p.status === "pending" && (
                  <Button size="sm" variant="outline" onClick={() => setStatus.mutate({ pid: p.id, status: "issued" })}>
                    請款
                  </Button>
                )}
                {canFinance && p.status !== "paid" && (
                  <Button size="sm" onClick={() => setStatus.mutate({ pid: p.id, status: "paid" })}>
                    標記收款
                  </Button>
                )}
                {canFinance && (
                  <button
                    className="text-xs text-muted-foreground hover:text-foreground"
                    onClick={() => del.mutate(p.id)}
                  >
                    刪除
                  </button>
                )}
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

/* ---------- 缺失 / 驗收 ---------- */
const SEV: Record<PunchSeverity, { t: string; c: "default" | "secondary" | "outline" }> = {
  low: { t: "輕微", c: "secondary" },
  medium: { t: "一般", c: "outline" },
  high: { t: "嚴重", c: "default" },
};
const PUNCH_STATUS: { v: PunchStatus; t: string }[] = [
  { v: "open", t: "待處理" },
  { v: "in_progress", t: "改善中" },
  { v: "fixed", t: "待驗證" },
  { v: "verified", t: "已驗收" },
  { v: "wontfix", t: "保留" },
];
function PunchTab({ id }: { id: string }) {
  const qc = useQueryClient();
  const key = ["admin", "punch", id];
  const base = `/api/projects/${id}/punch-items`;
  const { data } = useQuery({ queryKey: key, queryFn: () => apiGet<PunchItem[]>(base) });
  const [f, setF] = useState({ title: "", location: "", severity: "medium" as PunchSeverity, due_date: "" });
  const inval = () => qc.invalidateQueries({ queryKey: key });

  const create = useMutation({
    mutationFn: () =>
      apiPost(base, {
        title: f.title,
        location: f.location || null,
        severity: f.severity,
        due_date: f.due_date || null,
      }),
    onSuccess: () => {
      setF({ title: "", location: "", severity: "medium", due_date: "" });
      inval();
    },
  });
  const patch = useMutation({
    mutationFn: ({ iid, body }: { iid: string; body: Record<string, unknown> }) =>
      apiPatch(`${base}/${iid}`, body),
    onSuccess: inval,
  });
  const del = useMutation({ mutationFn: (iid: string) => apiDelete(`${base}/${iid}`), onSuccess: inval });
  const uploadFix = useMutation({
    mutationFn: ({ item, file }: { item: PunchItem; file: File }) =>
      apiUpload("/api/uploads?folder=punch-items", file).then((r) =>
        apiPatch(`${base}/${item.id}`, { fix_photos: [...item.fix_photos, r.url] }),
      ),
    onSuccess: inval,
  });

  const openCount = data?.filter((i) => i.status !== "verified" && i.status !== "wontfix").length ?? 0;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>新增缺失</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          <input
            className={inputCls + " flex-1 min-w-40"}
            placeholder="缺失描述（如：主臥窗框矽利康收邊不平）"
            value={f.title}
            onChange={(e) => setF({ ...f, title: e.target.value })}
          />
          <input
            className={inputCls + " w-28"}
            placeholder="位置"
            value={f.location}
            onChange={(e) => setF({ ...f, location: e.target.value })}
          />
          <select
            className={inputCls}
            value={f.severity}
            onChange={(e) => setF({ ...f, severity: e.target.value as PunchSeverity })}
          >
            <option value="low">輕微</option>
            <option value="medium">一般</option>
            <option value="high">嚴重</option>
          </select>
          <input
            className={inputCls + " w-40"}
            type="date"
            value={f.due_date}
            onChange={(e) => setF({ ...f, due_date: e.target.value })}
          />
          <Button size="sm" disabled={!f.title || create.isPending} onClick={() => create.mutate()}>
            新增
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>
            缺失清單
            <span className="text-sm font-normal text-muted-foreground">未結案 {openCount} 項</span>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {data?.length === 0 && <p className="text-sm text-muted-foreground">尚無缺失，驗收乾淨 ✨</p>}
          {data?.map((i) => (
            <div key={i.id} className="rounded-md border p-3 space-y-2">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="font-medium">{i.title}</p>
                  <p className="text-xs text-muted-foreground">
                    {i.location ?? "—"}
                    {i.due_date ? ` · 期限 ${i.due_date}` : ""}
                  </p>
                </div>
                <Badge variant={SEV[i.severity].c}>{SEV[i.severity].t}</Badge>
              </div>
              {(i.photos.length > 0 || i.fix_photos.length > 0) && (
                <div className="flex flex-wrap gap-2">
                  {i.photos.map((u) => (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img key={u} src={u} alt="缺失" className="h-14 w-14 rounded object-cover border" />
                  ))}
                  {i.fix_photos.map((u) => (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img key={u} src={u} alt="改善" className="h-14 w-14 rounded object-cover border border-accent" />
                  ))}
                </div>
              )}
              <div className="flex items-center gap-2">
                <select
                  className={inputCls}
                  value={i.status}
                  onChange={(e) => patch.mutate({ iid: i.id, body: { status: e.target.value } })}
                >
                  {PUNCH_STATUS.map((s) => (
                    <option key={s.v} value={s.v}>
                      {s.t}
                    </option>
                  ))}
                </select>
                <label className="cursor-pointer rounded-md border px-2 py-1 text-xs hover:bg-secondary">
                  上傳改善照
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (file) uploadFix.mutate({ item: i, file });
                      e.target.value = "";
                    }}
                  />
                </label>
                <button
                  className="ml-auto text-xs text-muted-foreground hover:text-foreground"
                  onClick={() => del.mutate(i.id)}
                >
                  刪除
                </button>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
