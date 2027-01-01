import type { Note, QuickEntry } from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ parent, params }) {
  const [note, history] = await Promise.all([
    loadPage<Note>(parent, `/api/notes/${params.id}`),
    loadPage<QuickEntry[]>(parent, "/api/quick"),
  ]);
  app.history = history ?? [];
  return { note };
}
