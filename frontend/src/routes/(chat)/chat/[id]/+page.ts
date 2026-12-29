import type { Conversation } from "#lib/api.ts";
import { Chat, recall, remember } from "#lib/chat.svelte.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ params, parent }) {
  const known = recall(params.id);
  if (known) return { chat: known };
  const conversation = await loadPage<Conversation>(parent, `/api/conversations/${params.id}`);
  return { chat: conversation && remember(new Chat(conversation)) };
}
