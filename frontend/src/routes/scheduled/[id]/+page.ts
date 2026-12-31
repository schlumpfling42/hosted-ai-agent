import type { Conversation } from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";
import { Chat } from "#lib/chat.svelte.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ params, parent }) {
  const result = await loadPage<Conversation>(parent, `/api/conversations/${params.id}`);
  // The list may still say that it is running.
  if (result) await app.loadSchedules();
  return { result, chat: result && new Chat(result, true, app.loadSchedules) };
}
