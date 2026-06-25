"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiPost } from "@/lib/api";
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
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  DialogClose,
} from "@/components/ui/dialog";

interface ProjectRow {
  id: string;
  name: string;
  address: string | null;
  status: string;
  budget_total: number | null;
  line_track_token: string;
}

interface ClientRow {
  id: string;
  name: string;
}

export default function AdminProjectsPage() {
  const qc = useQueryClient();
  const { data: projects } = useQuery({
    queryKey: ["admin", "projects"],
    queryFn: () => apiGet<ProjectRow[]>("/api/projects"),
  });
  const { data: clients } = useQuery({
    queryKey: ["admin", "clients"],
    queryFn: () => apiGet<ClientRow[]>("/api/clients"),
  });

  const [name, setName] = useState("");
  const [clientId, setClientId] = useState("");
  const [open, setOpen] = useState(false);

  const create = useMutation({
    mutationFn: () =>
      apiPost("/api/projects", { name, client_id: clientId, seed_default_milestones: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "projects"] });
      setName("");
      setOpen(false);
    },
  });

  return (
    <main className="container py-10">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">案場管理</h1>
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogTrigger asChild>
            <Button>+ 新增案場</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>新增案場</DialogTitle>
            </DialogHeader>
            <div className="space-y-3">
              <label className="block text-sm">
                案場名稱
                <input
                  className="mt-1 w-full rounded-md border bg-background px-3 py-2"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              <label className="block text-sm">
                業主
                <select
                  className="mt-1 w-full rounded-md border bg-background px-3 py-2"
                  value={clientId}
                  onChange={(e) => setClientId(e.target.value)}
                >
                  <option value="">— 選擇業主 —</option>
                  {clients?.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <DialogClose asChild>
                  <Button variant="outline">取消</Button>
                </DialogClose>
                <Button onClick={() => create.mutate()} disabled={!name || !clientId || create.isPending}>
                  建立（含 9 個預設里程碑）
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
              <TableHead>案場</TableHead>
              <TableHead>地址</TableHead>
              <TableHead>狀態</TableHead>
              <TableHead>追蹤連結</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {projects?.map((p) => (
              <TableRow key={p.id}>
                <TableCell>
                  <Link className="font-medium underline-offset-4 hover:underline" href={`/admin/projects/${p.id}`}>
                    {p.name}
                  </Link>
                </TableCell>
                <TableCell>{p.address ?? "—"}</TableCell>
                <TableCell>
                  <Badge variant="secondary">{p.status}</Badge>
                </TableCell>
                <TableCell>
                  <Link className="text-accent underline-offset-4 hover:underline" href={`/track/${p.line_track_token}`} target="_blank">
                    業主頁 ↗
                  </Link>
                </TableCell>
              </TableRow>
            ))}
            {projects?.length === 0 && (
              <TableRow>
                <TableCell colSpan={4} className="text-center text-muted-foreground">
                  尚無案場，點右上角新增。
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
    </main>
  );
}
