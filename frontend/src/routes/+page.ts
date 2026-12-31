import type { QuickEntry } from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ parent }) {
  app.history = (await loadPage<QuickEntry[]>(parent, "/api/quick")) ?? [];
}
