import type { Conversation } from "#lib/api.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ params, parent }) {
  return { conversation: await loadPage<Conversation>(parent, `/api/conversations/${params.id}`) };
}
