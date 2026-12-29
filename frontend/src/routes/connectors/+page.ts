import type { Connector } from "#lib/api.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ parent, depends }) {
  depends("app:connectors");
  return { connectors: (await loadPage<Connector[]>(parent, "/api/connectors")) ?? [] };
}
