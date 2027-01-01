import type { Conversation, QuickEntry } from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ parent }) {
  app.history = (await loadPage<QuickEntry[]>(parent, "/api/quick")) ?? [];
  // One may still be going, or wait for an answer, since the app was last open.
  const running = app.history.find((e) => e.waiting) ?? app.history.find((e) => e.running);
  return { running: running && (await loadPage<Conversation>(parent, `/api/conversations/${running.id}`)) };
}
