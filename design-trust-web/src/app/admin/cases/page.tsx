"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost, type Case } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";

const EMPTY = {
  title: "",
  description: "",
  panel_1_floor_plan: "",
  panel_2_render: "",
  panel_3_photo: "",
  verified: false,
  published: true,
};

export default function AdminCasesPage() {
  const qc = useQueryClient();
  const { data: cases } = useQuery({
    queryKey: ["admin", "cases"],
    queryFn: () => apiGet<Case[]>("/api/cases?include_unpublished=true"),
  });

  const [form, setForm] = useState({ ...EMPTY });
  const [open, setOpen] = useState(false);

  const create = useMutation({
    mutationFn: () => apiPost("/api/cases", form),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "cases"] });
      qc.invalidateQueries({ queryKey: ["cases"] });
      setForm({ ...EMPTY });
      setOpen(false);
    },
  });

  const field = (key: keyof typeof EMPTY, label: string, placeholder = "") => (
    <label className="block text-sm">
      {label}
      <input
        className="mt-1 w-full rounded-md border bg-background px-3 py-2"
        placeholder={placeholder}
        value={form[key] as string}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
      />
    </label>
  );

  return (
    <main className="container py-10">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">作品集管理</h1>
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogTrigger asChild>
            <Button>+ 新增案例</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>新增作品集案例</DialogTitle>
            </DialogHeader>
            <div className="max-h-[70vh] space-y-3 overflow-y-auto pr-1">
              {field("title", "標題", "大安區 28 坪 三房兩廳")}
              {field("description", "說明")}
              {field("panel_1_floor_plan", "平面施工圖 URL")}
              {field("panel_2_render", "渲染圖 URL")}
              {field("panel_3_photo", "完工照 URL")}
              <p className="text-xs text-muted-foreground">
                R2 接上後可改成上傳圖片；目前先貼圖片網址。
              </p>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={form.verified}
                  onChange={(e) => setForm({ ...form, verified: e.target.checked })}
                />
                同視角驗證 badge
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={form.published}
                  onChange={(e) => setForm({ ...form, published: e.target.checked })}
                />
                發布到首頁
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <DialogClose asChild>
                  <Button variant="outline">取消</Button>
                </DialogClose>
                <Button onClick={() => create.mutate()} disabled={!form.title || create.isPending}>
                  建立
                </Button>
              </div>
            </div>
          </DialogContent>
        </Dialog>
      </div>

      <div className="mt-6 rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>標題</TableHead>
              <TableHead>三格</TableHead>
              <TableHead>驗證</TableHead>
              <TableHead>狀態</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {cases?.map((c) => {
              const panels = [c.panel_1_floor_plan, c.panel_2_render, c.panel_3_photo].filter(
                Boolean
              ).length;
              return (
                <TableRow key={c.case_id}>
                  <TableCell className="font-medium">{c.title}</TableCell>
                  <TableCell>{panels}/3</TableCell>
                  <TableCell>{c.verified ? <Badge variant="accent">✓</Badge> : "—"}</TableCell>
                  <TableCell>
                    <Badge variant={c.published ? "default" : "secondary"}>
                      {c.published ? "已發布" : "草稿"}
                    </Badge>
                  </TableCell>
                </TableRow>
              );
            })}
            {cases?.length === 0 && (
              <TableRow>
                <TableCell colSpan={4} className="text-center text-muted-foreground">
                  尚無案例,點右上角新增。
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
    </main>
  );
}
