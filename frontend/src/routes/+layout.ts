import { api, ApiError, type Config } from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";

// Everything here needs a signed-in person, so the pages are drawn in the browser only.
export const ssr = false;

export async function load() {
  try {
    [app.config] = await Promise.all([api<Config>("/api/config"), app.loadChats()]);
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 401)) throw error;
    app.config = null;
  }
  return { signedIn: app.config !== null };
}
