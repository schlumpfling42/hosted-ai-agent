import { api, ApiError, type Config } from "#lib/api.ts";
import { app, type Theme } from "#lib/app.svelte.ts";

// Everything here needs a signed-in person, so the pages are drawn in the browser only.
export const ssr = false;

export async function load() {
  app.setTheme((localStorage.getItem("theme") as Theme) ?? "auto");
  app.liveText = localStorage.getItem("live-text") === "on";
  app.phoneSpeech = localStorage.getItem("phone-speech") === "on";
  try {
    app.offline = false;
    [app.config] = await Promise.all([
      api<Config>("/api/config"),
      app.loadChats(),
      app.loadSchedules(),
      app.loadNews(),
      app.loadNotes(),
    ]);
  } catch (error) {
    app.config = null;
    app.offline = !(error instanceof ApiError);
    if (!app.offline && (error as ApiError).status !== 401) throw error;
  }
  return { signedIn: app.config !== null };
}
