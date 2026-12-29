import type { LoginSession } from "#lib/api.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ parent, depends }) {
  depends("app:account");
  const [me, sessions] = await Promise.all([
    loadPage<{ email: string }>(parent, "/api/me"),
    loadPage<LoginSession[]>(parent, "/api/login-sessions"),
  ]);
  return { email: me?.email ?? "", sessions: sessions ?? [] };
}
