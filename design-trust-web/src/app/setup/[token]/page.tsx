"use client";

// 統包自助開案精靈（權杖連結版）。外部手機瀏覽器開啟，免登入，權杖即認證。
// 走同源 /api/setup/*（next.config rewrite → FastAPI /setup/*），零 CORS。
// 四步：案名地址 → 業主稱呼 → 工種排期 → 總覽確認 → 完成頁。

import { useEffect, useMemo, useState } from "react";

type Crew = { id: string; name: string; category: string | null; binding_code: string | null; binding_status: string };
type Trade = {
  crew_id: string | null;
  crew_name: string;
  category: string | null;
  date_start: string | null;
  date_end: string | null;
  conflict_overridden: boolean;
};
type Conflict = {
  trade_a: string; category_a: string | null;
  trade_b: string; category_b: string | null;
  overlap_start: string; overlap_end: string;
};
type Completion = {
  project_id: string; project_name: string; client_name: string | null;
  owner_binding_code: string | null; status: string;
};
type NewCrewCode = { name: string; category: string | null; binding_code: string };

const C = {
  ink: "#0f172a", muted: "#64748b", line: "#e2e8f0", bg: "#f8fafc",
  brand: "#2563eb", ok: "#059669", warn: "#b45309", warnBg: "#fffbeb", danger: "#dc2626",
};
const box: React.CSSProperties = {
  border: `1px solid ${C.line}`, borderRadius: 12, background: "#fff", padding: 16, marginBottom: 12,
};
const label: React.CSSProperties = { display: "block", fontSize: 13, color: C.muted, marginBottom: 4, fontWeight: 600 };
const input: React.CSSProperties = {
  width: "100%", boxSizing: "border-box", padding: "11px 12px", fontSize: 16, // 16px 防 iOS 縮放
  border: `1px solid ${C.line}`, borderRadius: 8, background: "#fff", color: C.ink,
};
const btn = (bg: string): React.CSSProperties => ({
  width: "100%", padding: "13px 16px", fontSize: 16, fontWeight: 700, color: "#fff",
  background: bg, border: "none", borderRadius: 10, cursor: "pointer",
});
const btnGhost: React.CSSProperties = {
  ...btn("#fff"), color: C.muted, border: `1px solid ${C.line}`,
};

async function api<T>(path: string, opts: { method?: string; token?: string; body?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.token) headers["X-Setup-Token"] = opts.token;
  const res = await fetch(`/api/setup${path}`, {
    method: opts.method ?? "GET",
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) {
    let detail = `錯誤 ${res.status}`;
    try { const j = await res.json(); detail = j.detail || detail; } catch { /* ignore */ }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

function CopyRow({ text, share }: { text: string; share: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      onClick={async () => { await navigator.clipboard?.writeText(share); setCopied(true); setTimeout(() => setCopied(false), 1500); }}
      style={{ ...btnGhost, marginTop: 6, textAlign: "left", fontSize: 14 }}
    >
      📋 {copied ? "已複製轉傳文案！" : `複製${text}轉傳文案`}
    </button>
  );
}

export default function SetupWizardPage({ params }: { params: { token: string } }) {
  const { token } = params;

  const [loading, setLoading] = useState(true);
  const [fatal, setFatal] = useState<string | null>(null);
  const [crews, setCrews] = useState<Crew[]>([]);
  const [step, setStep] = useState(1);

  // form state
  const [projectName, setProjectName] = useState("");
  const [address, setAddress] = useState("");
  const [ownerName, setOwnerName] = useState("");
  const [trades, setTrades] = useState<Trade[]>([
    { crew_id: null, crew_name: "", category: null, date_start: null, date_end: null, conflict_overridden: false },
  ]);
  const [conflicts, setConflicts] = useState<Conflict[]>([]);
  const [overridden, setOverridden] = useState(false);
  const [newCrewCodes, setNewCrewCodes] = useState<NewCrewCode[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [submitErr, setSubmitErr] = useState<string | null>(null);
  const [done, setDone] = useState<Completion | null>(null);

  useEffect(() => {
    type Prefill = { project_name?: string; address?: string | null; owner_name?: string; trades?: Trade[] };
    api<{ crews: Crew[]; prefill: Prefill | null }>(`/${token}`)
      .then((d) => {
        setCrews(d.crews);
        const p = d.prefill;
        if (p && (p.project_name || p.owner_name || (p.trades && p.trades.length))) {
          // 創辦人建的草稿：預填欄位，直接落在總覽步驟讓統包檢視→微調→送出。
          if (p.project_name) setProjectName(p.project_name);
          if (p.address) setAddress(p.address);
          if (p.owner_name) setOwnerName(p.owner_name);
          if (p.trades && p.trades.length) {
            setTrades(p.trades.map((t) => ({
              crew_id: t.crew_id ?? null, crew_name: t.crew_name ?? "", category: t.category ?? null,
              date_start: t.date_start ?? null, date_end: t.date_end ?? null, conflict_overridden: false,
            })));
          }
          setStep(4);
        }
      })
      .catch((e) => setFatal(e.message))
      .finally(() => setLoading(false));
  }, [token]);

  // debounced conflict check when trade dates change
  useEffect(() => {
    const withDates = trades.filter((t) => t.date_start && t.date_end);
    if (withDates.length < 2) { setConflicts([]); return; }
    const h = setTimeout(() => {
      api<{ has_conflicts: boolean; conflicts: Conflict[] }>(`/conflict-check`, { method: "POST", token, body: { trades } })
        .then((d) => { setConflicts(d.conflicts); if (!d.has_conflicts) setOverridden(false); })
        .catch(() => { /* 撞期檢查失敗不擋流程 */ });
    }, 300);
    return () => clearTimeout(h);
  }, [trades, token]);

  const validTrades = useMemo(
    () => trades.filter((t) => t.crew_name.trim() && t.date_start && t.date_end),
    [trades]
  );

  function setTrade(i: number, patch: Partial<Trade>) {
    setTrades((prev) => prev.map((t, idx) => (idx === i ? { ...t, ...patch } : t)));
  }
  function pickCrew(i: number, crewId: string) {
    const c = crews.find((x) => x.id === crewId);
    setTrade(i, { crew_id: crewId, crew_name: c?.name ?? "", category: c?.category ?? null });
  }

  async function addCrewInline(i: number, name: string, category: string) {
    if (!name.trim()) return;
    try {
      const c = await api<NewCrewCode & { id: string }>(`/crews`, { method: "POST", token, body: { name: name.trim(), category: category.trim() || null } });
      setCrews((prev) => [...prev, { id: c.id, name: c.name, category: c.category, binding_code: c.binding_code, binding_status: "pending" }]);
      setNewCrewCodes((prev) => [...prev, { name: c.name, category: c.category, binding_code: c.binding_code }]);
      setTrade(i, { crew_id: c.id, crew_name: c.name, category: c.category });
    } catch (e) {
      alert((e as Error).message);
    }
  }

  async function submit() {
    setSubmitting(true); setSubmitErr(null);
    try {
      const payload = {
        owner_name: ownerName.trim(),
        project_name: projectName.trim(),
        address: address.trim() || null,
        trades: validTrades.map((t) => ({ ...t, conflict_overridden: overridden })),
      };
      const res = await api<Completion>(`/submit`, { method: "POST", token, body: payload });
      setDone(res);
    } catch (e) {
      setSubmitErr((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  const wrap: React.CSSProperties = {
    maxWidth: 560, margin: "0 auto", padding: "20px 16px 48px",
    fontFamily: '-apple-system,"PingFang TC","Noto Sans TC",system-ui,sans-serif', color: C.ink,
  };

  if (loading) return <div style={{ ...wrap, textAlign: "center", paddingTop: 80, color: C.muted }}>載入中…</div>;

  if (fatal) return (
    <div style={{ minHeight: "100vh", background: C.bg }}>
      <div style={{ ...wrap, textAlign: "center", paddingTop: 64 }}>
        <div style={{ fontSize: 40 }}>🔗</div>
        <h2 style={{ fontSize: 19 }}>連結已失效</h2>
        <p style={{ color: C.muted, fontSize: 15 }}>{fatal}</p>
        <p style={{ color: C.muted, fontSize: 14 }}>請回 LINE 對機器人輸入「<b>開案</b>」重新取得連結。</p>
      </div>
    </div>
  );

  if (done) return (
    <div style={{ minHeight: "100vh", background: C.bg }}>
      <div style={wrap}>
        <div style={{ textAlign: "center", marginBottom: 16 }}>
          <div style={{ fontSize: 40 }}>✅</div>
          <h2 style={{ fontSize: 20, margin: "6px 0" }}>案場已建立</h2>
          <p style={{ color: C.muted, fontSize: 14, margin: 0 }}>把下面的綁定碼轉給對應的人，就完成了。</p>
        </div>
        <div style={box}>
          <div style={{ fontSize: 13, color: C.muted }}>案場</div>
          <div style={{ fontSize: 17, fontWeight: 700 }}>{done.project_name}</div>
          {done.client_name && <div style={{ fontSize: 14, color: C.muted, marginTop: 2 }}>業主：{done.client_name}</div>}
        </div>
        {done.owner_binding_code && (
          <div style={box}>
            <div style={{ fontSize: 13, color: C.muted }}>🏠 業主綁定碼</div>
            <div style={{ fontSize: 24, fontWeight: 800, letterSpacing: 2, color: C.brand }}>{done.owner_binding_code}</div>
            <CopyRow text="業主" share={`您好，請加入我們的 LINE 官方帳號後輸入這組綁定碼，即可收到「${done.project_name}」的進度通知：\n${done.owner_binding_code}`} />
          </div>
        )}
        {newCrewCodes.length > 0 && (
          <div style={box}>
            <div style={{ fontSize: 13, color: C.muted, marginBottom: 6 }}>👷 新工班綁定碼</div>
            {newCrewCodes.map((c) => (
              <div key={c.binding_code} style={{ paddingTop: 8, borderTop: `1px solid ${C.line}`, marginTop: 8 }}>
                <div style={{ fontSize: 15, fontWeight: 700 }}>{c.name}{c.category ? `（${c.category}）` : ""}：<span style={{ color: C.brand, letterSpacing: 1 }}>{c.binding_code}</span></div>
                <CopyRow text="工班" share={`${c.name}你好，請加入我們的 LINE 官方帳號後輸入這組綁定碼完成綁定：\n${c.binding_code}`} />
              </div>
            ))}
          </div>
        )}
        <p style={{ textAlign: "center", color: C.muted, fontSize: 13, marginTop: 16 }}>可以關掉此頁了。</p>
      </div>
    </div>
  );

  const canNext1 = projectName.trim().length > 0;
  const canNext2 = ownerName.trim().length > 0;
  const canNext3 = validTrades.length > 0;
  const conflictBlocks = conflicts.length > 0 && !overridden;

  return (
    <div style={{ minHeight: "100vh", background: C.bg }}>
      <div style={wrap}>
        <div style={{ textAlign: "center", marginBottom: 8 }}>
          <div style={{ fontSize: 12, color: C.muted, border: `1px solid ${C.line}`, borderRadius: 999, padding: "3px 12px", display: "inline-block", background: "#fff" }}>
            自助開案精靈 · 第 {step}/4 步
          </div>
        </div>

        {step === 1 && (
          <>
            <h2 style={{ fontSize: 19 }}>這個案叫什麼？</h2>
            <div style={box}>
              <label style={label}>案場名稱</label>
              <input style={input} value={projectName} onChange={(e) => setProjectName(e.target.value)} placeholder="例：信義路王宅" />
              <div style={{ height: 12 }} />
              <label style={label}>地址（可留空）</label>
              <input style={input} value={address} onChange={(e) => setAddress(e.target.value)} placeholder="例：台北市信義區…" />
            </div>
            <button style={btn(canNext1 ? C.brand : "#cbd5e1")} disabled={!canNext1} onClick={() => setStep(2)}>下一步</button>
          </>
        )}

        {step === 2 && (
          <>
            <h2 style={{ fontSize: 19 }}>業主怎麼稱呼？</h2>
            <div style={box}>
              <label style={label}>業主稱呼</label>
              <input style={input} value={ownerName} onChange={(e) => setOwnerName(e.target.value)} placeholder="例：王先生 / 陳小姐 / ○○公司" />
              <p style={{ fontSize: 12.5, color: C.muted, margin: "8px 0 0" }}>送出後會產生業主專屬綁定碼，你再轉給業主加 LINE。</p>
            </div>
            <button style={btn(canNext2 ? C.brand : "#cbd5e1")} disabled={!canNext2} onClick={() => setStep(3)}>下一步</button>
            <button style={{ ...btnGhost, marginTop: 8 }} onClick={() => setStep(1)}>上一步</button>
          </>
        )}

        {step === 3 && (
          <>
            <h2 style={{ fontSize: 19 }}>排工種與工期</h2>
            {trades.map((t, i) => (
              <div key={i} style={box}>
                <label style={label}>工班</label>
                <select style={{ ...input, appearance: "auto" }} value={t.crew_id ?? ""} onChange={(e) => {
                  if (e.target.value === "__new__") { const n = prompt("新工班名稱？"); if (n) { const cat = prompt("工種？（例：水電、泥作，可空）") ?? ""; addCrewInline(i, n, cat); } }
                  else pickCrew(i, e.target.value);
                }}>
                  <option value="">選擇工班…</option>
                  {crews.map((c) => <option key={c.id} value={c.id}>{c.name}{c.category ? `（${c.category}）` : ""}</option>)}
                  <option value="__new__">＋ 新增工班</option>
                </select>
                <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                  <div style={{ flex: 1 }}>
                    <label style={label}>進場日</label>
                    <input type="date" style={input} value={t.date_start ?? ""} onChange={(e) => setTrade(i, { date_start: e.target.value || null })} />
                  </div>
                  <div style={{ flex: 1 }}>
                    <label style={label}>完成日</label>
                    <input type="date" style={input} value={t.date_end ?? ""} onChange={(e) => setTrade(i, { date_end: e.target.value || null })} />
                  </div>
                </div>
                {trades.length > 1 && (
                  <button style={{ ...btnGhost, marginTop: 8, color: C.danger, fontSize: 13 }} onClick={() => setTrades((prev) => prev.filter((_, idx) => idx !== i))}>移除這列</button>
                )}
              </div>
            ))}
            <button style={{ ...btnGhost, marginBottom: 12 }} onClick={() => setTrades((prev) => [...prev, { crew_id: null, crew_name: "", category: null, date_start: null, date_end: null, conflict_overridden: false }])}>＋ 再加一個工種</button>

            {conflicts.length > 0 && (
              <div style={{ ...box, background: C.warnBg, borderColor: "#fde68a" }}>
                <div style={{ fontWeight: 700, color: C.warn }}>⚠ 工期重疊提醒</div>
                {conflicts.map((c, k) => (
                  <div key={k} style={{ fontSize: 13.5, color: "#78350f", marginTop: 4 }}>
                    {c.category_a || c.trade_a} 與 {c.category_b || c.trade_b} 在 {c.overlap_start}~{c.overlap_end} 重疊
                  </div>
                ))}
                <label style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 10, fontSize: 14 }}>
                  <input type="checkbox" checked={overridden} onChange={(e) => setOverridden(e.target.checked)} />
                  我知道，交叉施工照排
                </label>
              </div>
            )}

            <button style={btn(canNext3 && !conflictBlocks ? C.brand : "#cbd5e1")} disabled={!canNext3 || conflictBlocks} onClick={() => setStep(4)}>
              {conflictBlocks ? "請先確認工期重疊" : "下一步：總覽"}
            </button>
            <button style={{ ...btnGhost, marginTop: 8 }} onClick={() => setStep(2)}>上一步</button>
          </>
        )}

        {step === 4 && (
          <>
            <h2 style={{ fontSize: 19 }}>確認後送出</h2>
            <div style={box}>
              <div style={{ fontSize: 13, color: C.muted }}>案場</div>
              <div style={{ fontSize: 16, fontWeight: 700 }}>{projectName}{address ? ` · ${address}` : ""}</div>
              <div style={{ fontSize: 13, color: C.muted, marginTop: 10 }}>業主</div>
              <div style={{ fontSize: 16 }}>{ownerName}</div>
              <div style={{ fontSize: 13, color: C.muted, marginTop: 10 }}>工種排期</div>
              {validTrades.map((t, i) => (
                <div key={i} style={{ fontSize: 15, marginTop: 2 }}>• {t.crew_name}{t.category ? `（${t.category}）` : ""}：{t.date_start} ~ {t.date_end}</div>
              ))}
              {overridden && conflicts.length > 0 && <div style={{ fontSize: 12.5, color: C.warn, marginTop: 8 }}>（已確認工期重疊，照排）</div>}
            </div>
            {submitErr && <div style={{ ...box, background: "#fef2f2", borderColor: "#fecaca", color: C.danger, fontSize: 14 }}>送出失敗：{submitErr}</div>}
            <button style={btn(submitting ? "#cbd5e1" : C.ok)} disabled={submitting} onClick={submit}>
              {submitting ? "建立中…" : "確認，建立案場"}
            </button>
            <button style={{ ...btnGhost, marginTop: 8 }} disabled={submitting} onClick={() => setStep(3)}>上一步</button>
          </>
        )}
      </div>
    </div>
  );
}
