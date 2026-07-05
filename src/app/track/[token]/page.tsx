import { API_URL, type TrackData } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { TrackChangeOrders } from "@/components/track-change-orders";
import { notFound } from "next/navigation";

const ntd = (n: number) => `NT$${Math.round(n).toLocaleString()}`;
const PAY_STATUS: Record<string, string> = { pending: "待請款", issued: "已請款（待付款）", paid: "已付款" };

// 業主追蹤頁：token 即授權，不需登入（規格書 2.3 / 7.2）。
async function getTrack(token: string): Promise<TrackData | null> {
  const res = await fetch(`${API_URL}/track/${token}`, { cache: "no-store" });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`track ${token} failed: ${res.status}`);
  return res.json();
}

export default async function TrackPage({ params }: { params: { token: string } }) {
  const data = await getTrack(params.token);
  if (!data) notFound();

  return (
    <main className="container max-w-3xl py-10 space-y-8">
      <header>
        <h1 className="text-2xl font-bold">{data.project.name}</h1>
        <Badge variant="secondary" className="mt-2">
          狀態：{data.project.status}
        </Badge>
        <div className="mt-4 rounded-lg border bg-card p-4">
          <div className="flex items-baseline justify-between">
            <span className="text-sm text-muted-foreground">目前完成度</span>
            <span className="text-2xl font-bold text-primary">{data.completion_pct}%</span>
          </div>
          <div className="mt-2 h-2.5 w-full rounded-full bg-muted">
            <div className="h-2.5 rounded-full bg-primary" style={{ width: `${data.completion_pct}%` }} />
          </div>
        </div>
      </header>

      {/* 里程碑時間軸 */}
      <Card>
        <CardHeader>
          <CardTitle>施工進度</CardTitle>
        </CardHeader>
        <CardContent>
          <ol className="space-y-3">
            {data.milestones.map((m) => {
              const done = !!m.actual_date;
              return (
                <li key={m.id} className="flex items-start gap-3">
                  <span
                    className={
                      "mt-1 h-3 w-3 flex-none rounded-full " +
                      (done ? "bg-accent" : "border-2 border-muted-foreground/40")
                    }
                  />
                  <div className="min-w-0">
                    <p className="font-medium">{m.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {done ? `完成於 ${m.actual_date}` : m.planned_date ? `預計 ${m.planned_date}` : "待排程"}
                    </p>
                    {m.photos.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-2">
                        {m.photos.map((url) => (
                          <a key={url} href={url} target="_blank" rel="noreferrer">
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img src={url} alt={`${m.name} 現場照`} className="h-20 w-20 rounded-md object-cover border" />
                          </a>
                        ))}
                      </div>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        </CardContent>
      </Card>

      {/* 追加 / 變更項目（業主可確認） */}
      <TrackChangeOrders token={params.token} orders={data.change_orders} />

      {/* 期款狀態 */}
      {data.payments.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>付款進度</CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>期別</TableHead>
                  <TableHead>金額</TableHead>
                  <TableHead>應付日</TableHead>
                  <TableHead>狀態</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.payments.map((p) => (
                  <TableRow key={p.id}>
                    <TableCell>{p.phase}</TableCell>
                    <TableCell>{ntd(p.amount)}</TableCell>
                    <TableCell>{p.due_date ?? "—"}</TableCell>
                    <TableCell>
                      <Badge variant={p.status === "paid" ? "accent" : p.status === "issued" ? "default" : "secondary"}>
                        {PAY_STATUS[p.status]}
                      </Badge>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {/* 建材清冊 */}
      <Card>
        <CardHeader>
          <CardTitle>建材清冊</CardTitle>
        </CardHeader>
        <CardContent>
          {data.materials.length === 0 ? (
            <p className="text-sm text-muted-foreground">尚未登錄建材。</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>類別</TableHead>
                  <TableHead>品牌</TableHead>
                  <TableHead>型號</TableHead>
                  <TableHead>色號</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.materials.map((mat) => (
                  <TableRow key={mat.id}>
                    <TableCell>{mat.category}</TableCell>
                    <TableCell>{mat.brand ?? "—"}</TableCell>
                    <TableCell>{mat.model ?? "—"}</TableCell>
                    <TableCell>{mat.color_code ?? "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
