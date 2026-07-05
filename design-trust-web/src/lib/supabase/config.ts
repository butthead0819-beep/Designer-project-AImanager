// Supabase 設定是否就緒（key 未填時整站照常運作，填了才啟用登入閘門）。
export const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
export const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "";
export const supabaseEnabled =
  SUPABASE_URL.startsWith("http") && SUPABASE_ANON_KEY.length > 20;
