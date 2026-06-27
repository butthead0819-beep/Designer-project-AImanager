"use client";

import { createBrowserClient } from "@supabase/ssr";
import { SUPABASE_ANON_KEY, SUPABASE_URL, supabaseEnabled } from "./config";

let _client: ReturnType<typeof createBrowserClient> | null = null;

// 瀏覽器端 Supabase client（單例）。未設定 key 時回 null。
export function getSupabaseBrowser() {
  if (!supabaseEnabled) return null;
  if (!_client) _client = createBrowserClient(SUPABASE_URL, SUPABASE_ANON_KEY);
  return _client;
}

// 取目前登入者的 access token（給呼叫後端 API 帶 Authorization 用）。
export async function getAccessToken(): Promise<string | null> {
  const sb = getSupabaseBrowser();
  if (!sb) return null;
  const { data } = await sb.auth.getSession();
  return data.session?.access_token ?? null;
}
