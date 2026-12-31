import type { Schedule } from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ parent }) {
  app.schedules = (await loadPage<Schedule[]>(parent, "/api/schedules")) ?? [];
}
