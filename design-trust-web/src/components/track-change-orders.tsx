"use client";

import { useState } from "react";
import { API_URL, type ChangeOrder } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const CO_STATUS: Record<string, string> = {
  draft: "草稿",
  pending_client: "待您確認",
  approved: "您已確認",
  executed: "已執行",
  rejected: "已退回",
};
const ntd = (n: number) => `NT$${Math.round(n).toLocaleString()}`;

// 業主端：用 track token 確認 / 退回變更單（不需登入）。
export function TrackChangeOrders({ token, orders }: { token: string; orders: ChangeOrder[] }) {
  const [items, setItems] = useState(orders);
  const [busy, setBusy] = useState<string | null>(null);
  if (items.length === 0) return null;

  async function act(orderId: string, action: "approve" | "reject") {
    setBusy(orderId);
    try {
      const res = await fetch(`${API_URL}/track/${token}/change-orders/${orderId}/${action}`, {
        method: "POST",
      });
      if (!res.ok) throw new Error(String(res.status));
      const updated: ChangeOrder = await res.json();
      setItems((prev) => prev.map((o) => (o.id === orderId ? updated : o)));
    } catch {
      alert("操作失敗，請稍後再試或聯繫您的設計師。");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>追加 / 變更項目</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {items.map((o) => (
          <div key={o.id} className="rounded-md border p-3 space-y-2">
            <div className="flex items-start justify-between gap-3">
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
              <Badge
                variant={
                  o.status === "approved" || o.status === "executed"
                    ? "accent"
                    : o.status === "pending_client"
                      ? "default"
                      : "secondary"
                }
              >
                {CO_STATUS[o.status]}
              </Badge>
            </div>
            {o.status === "pending_client" && (
              <div className="flex gap-2">
                <Button size="sm" disabled={busy === o.id} onClick={() => act(o.id, "approve")}>
                  確認追加
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy === o.id}
                  onClick={() => act(o.id, "reject")}
                >
                  退回
                </Button>
              </div>
            )}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
