// What other apps on the phone share with this one. The service worker receives it before any page is open, and maybe
// before anyone is signed in. So it waits in the browser's storage until a page takes it.

/** `home` is the path of the app, such as / or /agent/. The service worker clears caches named agent:, so not that. */
const open = (home: string) => caches.open(`agent-shared:${home}`);
const NAME = "X-Name";

export type Shared = { files: File[]; text: string };

/** Reads the form that the manifest describes under share_target. */
export function readShare(form: FormData): Shared {
  const files = form.getAll("files").filter((f) => f instanceof File && (f.name || f.size)) as File[];
  const [title, text, url] = ["title", "text", "url"].map((name) => String(form.get(name) ?? "").trim());
  const parts = [text, url].filter(Boolean);
  // With a file, the title is mostly its name again.
  if (title && !files.length) parts.unshift(title);
  return {
    files,
    text: parts.filter((p, i) => !parts.some((q, j) => q.includes(p) && (q !== p || j < i))).join("\n"),
  };
}

export async function keepShare(home: string, { files, text }: Shared) {
  const cache = await open(home);
  const put = (body: BodyInit, headers: HeadersInit) =>
    cache.put(`${home}shared/${crypto.randomUUID()}`, new Response(body, { headers }));
  if (text) await put(text, {});
  for (const file of files) {
    const type = file.type || "application/octet-stream";
    await put(file, { "Content-Type": type, [NAME]: encodeURIComponent(file.name || "file") });
  }
}

/** Hands out each thing once, also when two pages ask. */
export async function takeShares(home: string): Promise<Shared> {
  const files: File[] = [];
  const texts: string[] = [];
  if (!globalThis.caches) return { files, text: "" }; // Only https addresses and localhost have it.
  const cache = await open(home);
  for (const key of await cache.keys()) {
    const kept = await cache.match(key);
    const body = await kept?.blob();
    if (!kept || !body || !(await cache.delete(key))) continue;
    const name = kept.headers.get(NAME);
    if (name === null) texts.push(await body.text());
    else files.push(new File([body], decodeURIComponent(name), { type: body.type }));
  }
  return { files, text: texts.join("\n") };
}
