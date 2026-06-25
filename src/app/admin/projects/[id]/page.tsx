"use client";

import { use } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost, type Milestone } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

// 案場詳頁：里程碑打卡（照片上傳 / 成本管理為 Phase 1 後續）。
export default function ProjectDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();

  const { data: milestones } = useQuery({
    queryKey: ["admin", "milestones", id],
    queryFn: () => apiGet<Milestone[]>(`/api/projects/${id}/milestones`),
  });

  const complete = useMutation({
    mutationFn: (mid: string) => apiPost(`/api/projects/${id}/milestones/${mid}/complete`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "milestones", id] }),
  });

  return (
    <main className="container max-w-3xl py-10 space-y-6">
      <h1 className="text-2xl font-bold">案場詳情</h1>

      <Card>
        <CardHeader>
          <CardTitle>里程碑打卡</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {milestones?.map((m) => {
            const done = !!m.actual_date;
            return (
              <div key={m.id} className="flex items-center justify-between gap-3 rounded-md border p-3">
                <div>
                  <p className="font-medium">{m.name}</p>
                  <p className="text-xs text-muted-foreground">
                    {done ? `完成於 ${m.actual_date}` : m.planned_date ? `預計 ${m.planned_date}` : "待排程"}
                  </p>
                </div>
                {done ? (
                  <Badge variant="accent">✓ 已完成</Badge>
                ) : (
                  <Button size="sm" onClick={() => complete.mutate(m.id)} disabled={complete.isPending}>
                    完成打卡（推播業主）
                  </Button>
                )}
              </div>
            );
          })}
        </CardContent>
      </Card>

      <p className="text-sm text-muted-foreground">
        照片上傳、成本 / 變更單、建材清冊的管理介面為 Phase 1 後續，API 已就緒。
      </p>
    </main>
  );
}
