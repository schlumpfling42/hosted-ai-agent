import type { StoredFile } from "#lib/api.ts";
import { loadPage } from "#lib/load.ts";

export async function load({ parent, depends }) {
  depends("app:files");
  return { files: (await loadPage<StoredFile[]>(parent, "/api/files")) ?? [] };
}
