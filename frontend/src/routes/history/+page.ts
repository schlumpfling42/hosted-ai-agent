import { app } from "#lib/app.svelte.ts";
import { loadWith } from "#lib/load.ts";

export async function load({ parent }) {
  await loadWith(parent, app.loadPast);
}
