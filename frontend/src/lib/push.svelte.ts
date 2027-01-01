// Notifications from the phone or the computer itself, which arrive while the app is closed. The service worker shows them.
import { api } from "./api.ts";

const WANTED = "push";
const WELCOME = "welcome"; // The first one, which only shows that it works.
const DECLINED = "push-declined";

/** Takes notifications away that are about something that was seen in the meantime, maybe on another device. */
export async function tidyNotifications(unseen: string[]) {
  const registration = await navigator.serviceWorker?.getRegistration();
  for (const shown of (await registration?.getNotifications?.()) ?? []) {
    if (shown.tag !== WELCOME && !unseen.includes(shown.tag)) shown.close();
  }
  // Computers show this number on the app's icon. Android puts its own dot there.
  if (unseen.length) await navigator.setAppBadge?.(unseen.length).catch(() => {});
  else await navigator.clearAppBadge?.().catch(() => {});
}

const sameKey = (key: ArrayBuffer | null | undefined, wanted: string) =>
  !!key &&
  btoa(String.fromCharCode(...new Uint8Array(key)))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(/=+$/, "") === wanted;

class Push {
  state = $state<"unsupported" | "blocked" | "off" | "on">("unsupported");
  /** The start page may offer it. */
  offered = $state(false);
  #key = "";

  /** Finds out how things are. The sign-in or the browser's address may be new, so the server hears of it again. */
  async start(key: string) {
    this.#key = key;
    if (!("serviceWorker" in navigator && "PushManager" in window && "Notification" in window)) return;
    this.state = Notification.permission === "denied" ? "blocked" : "off";
    this.offered = Notification.permission === "default" && !localStorage.getItem(DECLINED);
    if (Notification.permission !== "granted" || !localStorage.getItem(WANTED)) return;
    await this.#subscribe(false);
    this.state = "on";
  }

  /** Call it from a click, because browsers ask for the permission only then. */
  async switchOn() {
    const permission = await Notification.requestPermission();
    if (permission === "denied") this.state = "blocked";
    if (permission !== "granted") return;
    await this.#subscribe(true);
    localStorage.setItem(WANTED, "on");
    this.state = "on";
    this.offered = false;
  }

  async switchOff() {
    this.forget();
    this.state = "off";
    await api("/api/push", { method: "DELETE" });
    const registration = await navigator.serviceWorker.ready;
    await (await registration.pushManager.getSubscription())?.unsubscribe();
  }

  /** The next person who signs in here decides for themselves. */
  forget() {
    localStorage.removeItem(WANTED);
  }

  decline() {
    localStorage.setItem(DECLINED, "yes");
    this.offered = false;
  }

  async #subscribe(greet: boolean) {
    const { pushManager } = await navigator.serviceWorker.ready;
    let subscription = await pushManager.getSubscription();
    if (subscription && !sameKey(subscription.options.applicationServerKey, this.#key)) {
      await subscription.unsubscribe();
      subscription = null;
    }
    subscription ??= await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: this.#key });
    await api("/api/push", { method: "PUT", body: { ...subscription.toJSON(), greet } });
  }
}

export const push = new Push();
