// Makes the app installable, and lets it open at once, even without a connection. It keeps only the files of the
// app itself, and what other apps share until a page takes it. Chats, files and sign-ins always come from the server and
// are never stored here.
import { assets, immutable } from "$app/manifest";
import { self } from "$app/service-worker";
import { version } from "$app/env";
import { keepShare, readShare } from "../lib/share.ts";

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

/** Another app shares something. The manifest sends it here, and the server never sees this request. */
async function receive(request: Request) {
  try {
    await keepShare(HOME, readShare(await request.formData()));
    return Response.redirect(HOME, 303);
  } catch (error) {
    console.error(error);
    return Response.redirect(`${HOME}?error=share_failed`, 303);
  }
}

const windows = () => self.clients.matchAll({ type: "window", includeUncontrolled: true });
const inApp = (client: WindowClient) => new URL(client.url).pathname.startsWith(HOME);

/** See notifications.py for what the server sends, and when. Browsers insist that each message is shown. */
async function announce(message: {
  id: string;
  title: string;
  body: string;
  path: string;
  waiting: boolean;
}) {
  for (const client of (await windows()).filter(inApp)) client.postMessage({ type: "news" });
  const options = {
    body: message.body,
    tag: message.id, // A newer one about the same conversation takes the place of the one before.
    renotify: true,
    requireInteraction: message.waiting,
    icon: `${HOME}icon-192.png`,
    badge: `${HOME}badge-96.png`,
    data: { path: message.path },
  };
  await self.registration.showNotification(message.title, options);
}

self.addEventListener("push", (event) => {
  if (event.data) event.waitUntil(announce(event.data.json()));
});

/** Opens what the notification is about, in the app's window if there is one. */
async function open(path: string) {
  const all = (await windows()).filter(inApp);
  const client = all.find((c) => c.focused) ?? all[0];
  if (!client) {
    await self.clients.openWindow(HOME + path.slice(1));
    return;
  }
  await client.focus().catch(() => {});
  // The page goes there by itself, which keeps what someone was writing. If it doesn't answer, it is loading or stuck.
  const { port1, port2 } = new MessageChannel();
  const heard = new Promise<boolean>((resolve) => {
    port1.onmessage = () => resolve(true);
    setTimeout(() => resolve(false), 1000);
  });
  client.postMessage({ type: "open", path }, [port2]);
  if (!(await heard)) await client.navigate(HOME + path.slice(1));
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(open(event.notification.data.path));
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const { origin, pathname } = new URL(request.url);
  if (request.method === "POST" && origin === location.origin && pathname === `${HOME}share`) {
    event.respondWith(receive(request));
    return;
  }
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
