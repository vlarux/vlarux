import type { SupabaseClient } from "@supabase/supabase-js";

export type WaitlistResult =
  | { status: "submitted" }
  | { status: "unconfigured" }
  | { status: "error"; message: string };

let cachedClient: SupabaseClient | null | undefined;

async function getClient(): Promise<SupabaseClient | null> {
  if (cachedClient !== undefined) return cachedClient;
  const url = import.meta.env.VITE_SUPABASE_URL;
  const anonKey = import.meta.env.VITE_SUPABASE_ANON_KEY;
  if (!url || !anonKey) {
    cachedClient = null;
    return null;
  }
  const { createClient } = await import("@supabase/supabase-js");
  cachedClient = createClient(url, anonKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  return cachedClient;
}

export async function submitWaitlistSignup(params: {
  email: string;
  teamOrOrg?: string;
  robotStack?: string[];
  locale: "en" | "zh";
}): Promise<WaitlistResult> {
  const client = await getClient();
  if (!client) {
    return { status: "unconfigured" };
  }

  const { error } = await client.rpc("submit_waitlist", {
    p_email: params.email.trim(),
    p_team_or_org: (params.teamOrOrg ?? "").trim(),
    p_robot_stack: params.robotStack ?? [],
    p_locale: params.locale,
  });

  if (error) {
    return { status: "error", message: error.message };
  }
  return { status: "submitted" };
}
