// Makes the app installable, and lets it open at once, even without a connection. It keeps only the files of the
// app itself. Chats, files and sign-ins always come from the server and are never stored here.
import { assets, immutable } from "$app/manifest";
import { self } from "$app/service-worker";
import { version } from "$app/env";

// Other apps can share this address, so touch only what is under this path, and only this app's caches.
const HOME = new URL("./", location.href).pathname;
const CACHES = `agent:${HOME}:`;
const CACHE = CACHES + version;
const FILES = new Set([...immutable, ...assets].map(({ path }) => new URL(path, location.href).pathname));

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll([...FILES, HOME]))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((key) => key.startsWith(CACHES) && key !== CACHE).map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

async function openPage(request: Request) {
  try {
    return await fetch(request);
  } catch (error) {
    const page = await caches.match(HOME, { cacheName: CACHE });
    if (page) return page;
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (
    request.method !== "GET" ||
    origin !== location.origin ||
    /^(api|auth)\//.test(pathname.slice(HOME.length))
  )
    return;
  if (request.mode === "navigate") event.respondWith(openPage(request));
  else if (FILES.has(pathname)) {
    event.respondWith(caches.match(request, { cacheName: CACHE }).then((found) => found ?? fetch(request)));
  }
});
