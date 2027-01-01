import { app } from "#lib/app.svelte.ts";

export async function load({ parent }) {
  if ((await parent()).signedIn) await app.loadNews();
}
