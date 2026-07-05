"use client";

import { useQuery } from "@tanstack/react-query";
import { apiGet, type Case } from "@/lib/api";
import { SAMPLE_CASES } from "@/lib/sample-data";
import { CaseTriptych } from "@/components/case-triptych";

async function fetchCases(): Promise<Case[]> {
  try {
    const data = await apiGet<Case[]>("/api/cases");
    return data.length ? data : SAMPLE_CASES;
  } catch {
    // /api/cases 尚未實作時回退到樣本，方便先看版面
    return SAMPLE_CASES;
  }
}

export default function HomePage() {
  const { data, isLoading } = useQuery({ queryKey: ["cases"], queryFn: fetchCases });

  return (
    <main className="container py-12">
      <header className="mx-auto max-w-2xl text-center">
        <h1 className="text-3xl font-bold tracking-tight md:text-4xl">設計誠信 Design Trust</h1>
        <p className="mt-3 text-muted-foreground">
          看得見的設計承諾 — 平面圖、渲染圖、完工照，<strong>同視角親眼比對</strong>。
        </p>
      </header>

      <section className="mt-12 space-y-12">
        {isLoading && <p className="text-center text-muted-foreground">載入中…</p>}
        {data?.map((item) => (
          <CaseTriptych key={item.case_id} item={item} />
        ))}
      </section>
    </main>
  );
}
