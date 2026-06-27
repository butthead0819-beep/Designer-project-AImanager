// API base URL 由環境變數取得（規格書 7.2）
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// 帶上登入者的 Supabase access token（瀏覽器端才有；後端 ops API 會驗證）。
async function authHeaders(json = false): Promise<Record<string, string>> {
  const h: Record<string, string> = json ? { "Content-Type": "application/json" } : {};
  if (typeof window !== "undefined") {
    const { getAccessToken } = await import("./supabase/client");
    const token = await getAccessToken();
    if (token) h["Authorization"] = `Bearer ${token}`;
  }
  return h;
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, { cache: "no-store", headers: await authHeaders() });
  if (!res.ok) throw new Error(`GET ${path} failed: ${res.status}`);
  return res.json();
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: await authHeaders(true),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`POST ${path} failed: ${res.status}`);
  return res.json();
}

export async function apiPatch<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method: "PATCH",
    headers: await authHeaders(true),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`PATCH ${path} failed: ${res.status}`);
  return res.json();
}

export async function apiDelete(path: string): Promise<void> {
  const res = await fetch(`${API_URL}${path}`, { method: "DELETE", headers: await authHeaders() });
  if (!res.ok) throw new Error(`DELETE ${path} failed: ${res.status}`);
}

// --- 型別（對應後端 schemas）---
export interface Case {
  case_id: string;
  title: string;
  description?: string;
  panel_1_floor_plan: string;
  panel_2_render: string;
  panel_3_photo: string;
  verified: boolean;
  published?: boolean;
}

export interface Milestone {
  id: string;
  name: string;
  planned_date: string | null;
  actual_date: string | null;
  photos: string[];
}

export interface Material {
  id: string;
  category: string;
  brand: string | null;
  model: string | null;
  color_code: string | null;
}

export interface TrackData {
  project: { id: string; name: string; status: string };
  milestones: Milestone[];
  materials: Material[];
  completion_pct: number;
}
