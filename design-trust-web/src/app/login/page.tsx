"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { getSupabaseBrowser } from "@/lib/supabase/client";
import { supabaseEnabled } from "@/lib/supabase/config";
import { Button } from "@/components/ui/button";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const redirect = params.get("redirect") || "/admin/dashboard";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    const sb = getSupabaseBrowser();
    if (!sb) {
      setErr("尚未設定 Supabase。");
      return;
    }
    setLoading(true);
    const { error } = await sb.auth.signInWithPassword({ email, password });
    setLoading(false);
    if (error) {
      setErr("登入失敗:" + error.message);
      return;
    }
    router.push(redirect);
    router.refresh();
  }

  return (
    <main className="container flex min-h-[70vh] max-w-sm flex-col justify-center">
      <h1 className="mb-1 text-2xl font-bold">後台登入</h1>
      <p className="mb-6 text-sm text-muted-foreground">設計誠信 Design Trust 管理後台</p>
      {!supabaseEnabled && (
        <p className="mb-4 rounded-md bg-accent/10 p-3 text-sm text-accent">
          尚未設定 Supabase 金鑰,登入暫時停用。
        </p>
      )}
      <form onSubmit={submit} className="space-y-3">
        <input type="email" required placeholder="Email" value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="w-full rounded-md border bg-background px-3 py-2 text-sm" />
        <input type="password" required placeholder="密碼" value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="w-full rounded-md border bg-background px-3 py-2 text-sm" />
        {err && <p className="text-sm text-accent">{err}</p>}
        <Button type="submit" className="w-full" disabled={loading || !supabaseEnabled}>
          {loading ? "登入中…" : "登入"}
        </Button>
      </form>
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<main className="container py-10 text-muted-foreground">載入中…</main>}>
      <LoginForm />
    </Suspense>
  );
}
