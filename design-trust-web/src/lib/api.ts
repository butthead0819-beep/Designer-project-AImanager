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

// 檔案上傳（multipart）。/api/uploads 回 { url }；里程碑照片端點回該里程碑物件。
export async function apiUpload<T = { url: string }>(path: string, file: File): Promise<T> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: await authHeaders(), // 不帶 Content-Type，瀏覽器自動補 boundary
    body: fd,
  });
  if (!res.ok) throw new Error(`UPLOAD ${path} failed: ${res.status}`);
  return res.json();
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

export type ChangeOrderStatus =
  | "draft"
  | "pending_client"
  | "approved"
  | "executed"
  | "rejected";

export interface ChangeOrder {
  id: string;
  project_id: string;
  title: string;
  reason: string | null;
  diagram_url: string | null;
  amount: number;
  status: ChangeOrderStatus;
}

export type PaymentStatus = "pending" | "issued" | "paid";

export interface Payment {
  id: string;
  project_id: string;
  phase: string;
  amount: number;
  status: PaymentStatus;
  due_date: string | null;
  issued_date: string | null;
  paid_date: string | null;
  note: string | null;
  sort_order: number;
}

export type PunchSeverity = "low" | "medium" | "high";
export type PunchStatus = "open" | "in_progress" | "fixed" | "verified" | "wontfix";

export interface PunchItem {
  id: string;
  project_id: string;
  milestone_id: string | null;
  crew_id: string | null;
  title: string;
  description: string | null;
  location: string | null;
  category: string | null;
  severity: PunchSeverity;
  status: PunchStatus;
  photos: string[];
  fix_photos: string[];
  due_date: string | null;
  fixed_at: string | null;
  verified_at: string | null;
  created_at: string;
}

export interface Me {
  demo: boolean;
  email: string | null;
  is_staff: boolean;
  staff_id: string | null;
  name: string | null;
  role: "designer" | "contractor" | null;
}

export interface TrackData {
  project: { id: string; name: string; status: string; line_track_token: string };
  milestones: Milestone[];
  materials: Material[];
  change_orders: ChangeOrder[];
  payments: Payment[];
  completion_pct: number;
}
