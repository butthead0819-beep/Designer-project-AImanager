"use client";

// 創辦人建草稿 → 產生預填開案連結（設計文件 T9 / A1）。
// 填統包口頭給的案件資料，產生一條連結傳給統包；統包手機開啟即見已填，檢視微調即送出＝他自己開的案。

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet, apiPost } from "@/lib/api";

type Staff = { id: string; name: string; role: string; bound: boolean };
type DraftTrade = { crew_name: string; category: string; date_start: string; date_end: string };
type LinkResp = { url: string; token: string; expires_at: string };

export default function NewProjectDraftPage() {
  const staffQ = useQuery({ queryKey: ["staff"], queryFn: () => apiGet<Staff[]>("/api/staff") });
  const contractors = useMemo(() => (staffQ.data ?? []).filter((s) => s.role === "contractor"), [staffQ.data]);

  const [contractorId, setContractorId] = useState("");
  const [projectName, setProjectName] = useState("");
  const [address, setAddress] = useState("");
  const [ownerName, setOwnerName] = useState("");
  const [trades, setTrades] = useState<DraftTrade[]>([{ crew_name: "", category: "", date_start: "", date_end: "" }]);
  const [link, setLink] = useState<LinkResp | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  const activeContractor = contractorId || contractors[0]?.id || "";
  const canSubmit = activeContractor && projectName.trim() && ownerName.trim();

  function setTrade(i: number, patch: Partial<DraftTrade>) {
    setTrades((p) => p.map((t, idx) => (idx === i ? { ...t, ...patch } : t)));
  }

  async function generate() {
    setBusy(true); setErr(""); setLink(null);
    try {
      const body = {
        contractor_staff_id: activeContractor,
        project_name: projectName.trim(),
        address: address.trim() || null,
        owner_name: ownerName.trim(),
        trades: trades
          .filter((t) => t.crew_name.trim())
          .map((t) => ({
            crew_id: null, crew_name: t.crew_name.trim(), category: t.category.trim() || null,
            date_start: t.date_start || null, date_end: t.date_end || null,
          })),
      };
      const res = await apiPost<LinkResp>("/api/setup-links", body);
      setLink(res);
    } catch (e) {
      setErr((e as Error).message || "產生失敗");
    } finally {
      setBusy(false);
    }
  }

  const shareText = link
    ? `${projectName} 的開案連結（24 小時內有效，手機打開檢視後按送出即可）：\n${link.url}`
    : "";

  return (
    <div style={{ maxWidth: 640, margin: "0 auto", padding: 24 }}>
      <h1 style={{ fontSize: 22, fontWeight: 700, marginBottom: 4 }}>建立預填開案連結</h1>
      <p style={{ color: "#64748b", fontSize: 14, marginBottom: 20 }}>
        填入統包給的案件資料，產生連結傳給他。他手機打開時欄位已填好，檢視微調即送出——這個案就算他自己開的。
      </p>

      <div style={{ display: "grid", gap: 14 }}>
        <label>
          <div style={lbl}>指派統包</div>
          <select style={inp} value={activeContractor} onChange={(e) => setContractorId(e.target.value)}>
            {contractors.length === 0 && <option value="">（尚無統包，請先於後台建立）</option>}
            {contractors.map((c) => <option key={c.id} value={c.id}>{c.name}{c.bound ? "" : "（未綁 LINE）"}</option>)}
          </select>
        </label>
        <label><div style={lbl}>案場名稱</div><input style={inp} value={projectName} onChange={(e) => setProjectName(e.target.value)} placeholder="例：信義路王宅" /></label>
        <label><div style={lbl}>地址（可留空）</div><input style={inp} value={address} onChange={(e) => setAddress(e.target.value)} /></label>
        <label><div style={lbl}>業主稱呼</div><input style={inp} value={ownerName} onChange={(e) => setOwnerName(e.target.value)} placeholder="例：王先生" /></label>

        <div>
          <div style={lbl}>工種排期（統包可在連結裡調整工班與日期）</div>
          {trades.map((t, i) => (
            <div key={i} style={{ display: "grid", gridTemplateColumns: "1.2fr 1fr 1fr 1fr auto", gap: 6, marginBottom: 6 }}>
              <input style={inp} placeholder="工班名" value={t.crew_name} onChange={(e) => setTrade(i, { crew_name: e.target.value })} />
              <input style={inp} placeholder="工種" value={t.category} onChange={(e) => setTrade(i, { category: e.target.value })} />
              <input type="date" style={inp} value={t.date_start} onChange={(e) => setTrade(i, { date_start: e.target.value })} />
              <input type="date" style={inp} value={t.date_end} onChange={(e) => setTrade(i, { date_end: e.target.value })} />
              <button style={{ ...ghost, color: "#dc2626" }} onClick={() => setTrades((p) => p.filter((_, idx) => idx !== i))} disabled={trades.length === 1}>×</button>
            </div>
          ))}
          <button style={ghost} onClick={() => setTrades((p) => [...p, { crew_name: "", category: "", date_start: "", date_end: "" }])}>＋ 加一列</button>
        </div>

        <button style={{ ...primary, opacity: canSubmit && !busy ? 1 : 0.5 }} disabled={!canSubmit || busy} onClick={generate}>
          {busy ? "產生中…" : "產生預填連結"}
        </button>
        {err && <div style={{ color: "#dc2626", fontSize: 14 }}>錯誤：{err}</div>}
      </div>

      {link && (
        <div style={{ marginTop: 20, border: "1px solid #bbf7d0", background: "#f0fdf4", borderRadius: 12, padding: 16 }}>
          <div style={{ fontWeight: 700, color: "#166534", marginBottom: 6 }}>✅ 連結已產生（24 小時內有效）</div>
          <div style={{ fontSize: 13, wordBreak: "break-all", background: "#fff", border: "1px solid #e2e8f0", borderRadius: 8, padding: 10 }}>{link.url}</div>
          <button
            style={{ ...primary, marginTop: 10, background: copied ? "#059669" : "#2563eb" }}
            onClick={async () => { await navigator.clipboard?.writeText(shareText); setCopied(true); setTimeout(() => setCopied(false), 1500); }}
          >
            {copied ? "已複製轉傳文案！" : "📋 複製轉傳文案（傳給統包）"}
          </button>
        </div>
      )}
    </div>
  );
}

const lbl: React.CSSProperties = { fontSize: 13, fontWeight: 600, color: "#334155", marginBottom: 4 };
const inp: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "9px 11px", fontSize: 14, border: "1px solid #e2e8f0", borderRadius: 8 };
const primary: React.CSSProperties = { width: "100%", padding: "12px 16px", fontSize: 15, fontWeight: 700, color: "#fff", background: "#2563eb", border: "none", borderRadius: 10, cursor: "pointer" };
const ghost: React.CSSProperties = { padding: "8px 12px", fontSize: 13, background: "#fff", border: "1px solid #e2e8f0", borderRadius: 8, cursor: "pointer", color: "#64748b" };
