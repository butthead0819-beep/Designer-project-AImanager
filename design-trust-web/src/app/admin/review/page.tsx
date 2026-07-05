"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface Staff {
  id: string;
  name: string;
  role: string;
  bound: boolean;
}
interface Report {
  id: string;
  project_name: string | null;
  crew_name: string | null;
  milestone_name: string | null;
  photos: string[];
  status: string;
  created_at: string | null;
  note: string | null;
}

export default function ReviewQueuePage() {
  const qc = useQueryClient();
  const [reviewerId, setReviewerId] = useState<string>("");
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState("");

  const staffQ = useQuery({ queryKey: ["staff"], queryFn: () => apiGet<Staff[]>("/api/staff") });
  const reportsQ = useQuery({
    queryKey: ["crew-reports", "pending_review"],
    queryFn: () => apiGet<Report[]>("/api/crew-reports?status=pending_review"),
    refetchInterval: 30000,
  });

  // Reviewers = contractors (統包). Default to the first one.
  const reviewers = useMemo(
    () => (staffQ.data ?? []).filter((s) => s.role === "contractor"),
    [staffQ.data]
  );
  const activeReviewer = reviewerId || reviewers[0]?.id || "";

  const refresh = () => qc.invalidateQueries({ queryKey: ["crew-reports", "pending_review"] });

  const approve = useMutation({
    mutationFn: (v: { id: string; complete: boolean }) =>
      apiPost(`/api/crew-reports/${v.id}/approve`, { complete: v.complete, staff_id: activeReviewer }),
    onSuccess: (_d, v) => {
      setMsg(v.complete ? "已通過並標記完成，業主已收到通知。" : "已通過，業主已收到通知。");
      refresh();
    },
    onError: () => setMsg("操作失敗，請確認審查身分後重試。"),
  });

  const reject = useMutation({
    mutationFn: (v: { id: string; reason: string }) =>
      apiPost(`/api/crew-reports/${v.id}/reject`, { reason: v.reason, staff_id: activeReviewer }),
    onSuccess: () => {
      setMsg("已退回，退回原因已轉達工班。");
      setRejectingId(null);
      setReason("");
      refresh();
    },
    onError: () => setMsg("退回失敗，請確認審查身分後重試。"),
  });

  const busy = approve.isPending || reject.isPending;
  const reports = reportsQ.data ?? [];

  return (
    <main className="container space-y-6 py-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">驗證佇列</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            工班回報待您驗證。通過後系統才會更新里程碑並通知業主；退回會把原因轉達工班。
          </p>
        </div>
        <div className="text-right">
          <label className="mr-2 text-sm text-muted-foreground">審查身分</label>
          <select
            className="rounded-md border border-input bg-background px-3 py-1.5 text-sm"
            value={activeReviewer}
            onChange={(e) => setReviewerId(e.target.value)}
          >
            {reviewers.length === 0 && <option value="">（尚無統包）</option>}
            {reviewers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {msg && <p className="text-sm text-primary">{msg}</p>}
      {reviewers.length === 0 && (
        <p className="rounded-md bg-accent/10 p-3 text-sm text-accent">
          尚未有統包帳號，無法審查。請先在人員管理指派統包。
        </p>
      )}

      {reportsQ.isLoading ? (
        <p className="text-muted-foreground">載入中…</p>
      ) : reports.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-muted-foreground">
            目前沒有待驗證的回報 ✅
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {reports.map((r) => (
            <Card key={r.id}>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle className="text-base">
                    {r.milestone_name ?? "現場回報"}
                    <span className="ml-2 text-sm font-normal text-muted-foreground">{r.project_name ?? ""}</span>
                  </CardTitle>
                  <Badge variant="accent">待驗證</Badge>
                </div>
                <div className="text-xs text-muted-foreground">
                  工班：{r.crew_name ?? "—"}
                  {r.created_at && <>　·　{new Date(r.created_at).toLocaleString("zh-TW")}</>}
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                {r.note && <p className="text-sm">{r.note}</p>}
                {r.photos.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {r.photos.map((src, i) => (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        key={i}
                        src={src}
                        alt={`回報照片 ${i + 1}`}
                        className="h-28 w-28 rounded-md border object-cover"
                      />
                    ))}
                  </div>
                )}

                {rejectingId === r.id ? (
                  <div className="space-y-2">
                    <textarea
                      className="w-full rounded-md border border-input bg-background p-2 text-sm"
                      rows={2}
                      placeholder="退回原因（會轉達工班），例如：防水沒做滿，請補做。"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        disabled={busy || !reason.trim() || !activeReviewer}
                        onClick={() => reject.mutate({ id: r.id, reason: reason.trim() })}
                      >
                        送出退回
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => { setRejectingId(null); setReason(""); }}>
                        取消
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      disabled={busy || !activeReviewer}
                      onClick={() => approve.mutate({ id: r.id, complete: false })}
                    >
                      通過
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy || !activeReviewer}
                      onClick={() => approve.mutate({ id: r.id, complete: true })}
                    >
                      通過並標記完成
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy || !activeReviewer}
                      onClick={() => { setRejectingId(r.id); setReason(""); }}
                    >
                      退回
                    </Button>
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </main>
  );
}
