import {
  api,
  ApiError,
  upload,
  type ChatSummary,
  type Config,
  type News,
  type NoteSummary,
  type Past,
  type PastEntry,
  type QuickEntry,
  type Schedule,
  type StoredFile,
} from "./api.ts";
import { at } from "./at.ts";
import { isImage, downloadUrl } from "./format.ts";
import { tidyNotifications } from "./push.svelte.ts";
import type { Photo } from "./photo.ts";
import { takeShares } from "./share.ts";

export type Attachment = {
  key: string;
  name: string;
  mime: string;
  /** Set once the upload has finished. */
  id?: string;
  progress: number;
  preview?: string;
};

/** Chrome offers this event when the app can be installed. */
type InstallPrompt = Event & { prompt(): Promise<{ outcome: string }> };

export type Theme = "auto" | "light" | "dark";

/** What someone is about to send. It survives a visit to another page. */
class Draft {
  text = $state("");
  files = $state<Attachment[]>([]);
  model = $state("");

  attach({ id, name, mime }: StoredFile) {
    if (this.files.some((f) => f.id === id)) return;
    this.files.push({
      key: id,
      id,
      name,
      mime,
      progress: 1,
      preview: isImage(mime) ? downloadUrl(id) : undefined,
    });
  }

  remove(key: string) {
    this.files = this.files.filter((f) => f.key !== key);
  }

  async upload(files: Iterable<File>) {
    const one = async (file: File) => {
      const key = Math.random().toString(36);
      const preview = isImage(file.type) ? URL.createObjectURL(file) : undefined;
      this.files.push({ key, name: file.name, mime: file.type, progress: 0, preview });
      const entry = () => this.files.find((f) => f.key === key);
      try {
        const { id, mime } = await upload(file, (progress) => {
          const found = entry();
          if (found) found.progress = progress;
        });
        const found = entry();
        if (found) Object.assign(found, { id, mime, progress: 1 });
      } catch (error) {
        this.remove(key);
        app.fail(error, file.name);
      }
    };
    await Promise.all([...files].map(one));
  }
}

/** How much of the history is on the page at first, and how much "Show more" adds. */
const PAGE = 100;

class App {
  config = $state.raw<Config | null>(null);
  chats = $state<ChatSummary[]>([]);
  /** Quick prompts, the newest first. */
  history = $state.raw<QuickEntry[]>([]);
  /** What the history page shows, or null while it isn't open. */
  past = $state.raw<Past | null>(null);
  /** What the history page is narrowed down to. It survives a visit to one of the entries. */
  pastFilter = $state<{ kind: PastEntry["kind"] | ""; search: string; limit: number }>({
    kind: "",
    search: "",
    limit: PAGE,
  });
  schedules = $state.raw<Schedule[]>([]);
  /** What this person hasn't seen, and open questions, which come first. */
  news = $state.raw<News[]>([]);
  /** Markdown files, the last changed first. */
  notes = $state.raw<NoteSummary[]>([]);
  /** Was just taken on the start page, for the panel that opens next. */
  photo = $state.raw<Photo | null>(null);
  toast = $state("");
  signIn = $state.raw<{ label: string; url: string; host: string } | null>(null);
  theme = $state<Theme>("auto");
  /** Shows speech as text while someone speaks, and leaves it to them to send it. */
  liveText = $state(false);
  /** The phone's own speech recognition comes first, and the speech server is the fallback. */
  phoneSpeech = $state(false);
  /** The server can't be reached. */
  offline = $state(false);
  installPrompt = $state.raw<InstallPrompt | null>(null);
  /** The page of the chat that was open last. */
  chatPath = $state("/new");

  #drafts = new Map<string, Draft>();
  #timer: ReturnType<typeof setTimeout> | undefined;

  draft(path = this.chatPath): Draft {
    let draft = this.#drafts.get(path);
    if (!draft) this.#drafts.set(path, (draft = new Draft()));
    return draft;
  }

  fail(error: unknown, about = "") {
    if (error instanceof ApiError && error.status === 401) {
      this.config = null;
      return;
    }
    const message = error instanceof Error ? error.message : String(error);
    this.toast = about ? `${about}: ${message}` : message;
    clearTimeout(this.#timer);
    this.#timer = setTimeout(() => (this.toast = ""), 7000);
  }

  /** Runs an action from an event, and shows its error. */
  act = async (action: () => unknown) => {
    try {
      await action();
    } catch (error) {
      this.fail(error);
    }
  };

  #asked = new Map<string, number>();

  /** Leaves out an answer that a newer one is on its way for. It could bring back what was just deleted. */
  async #load<T>(path: string, show: (answer: T) => unknown, query = "") {
    const turn = (this.#asked.get(path) ?? 0) + 1;
    this.#asked.set(path, turn);
    const answer = await api<T>(path + query);
    if (this.#asked.get(path) === turn) await show(answer);
  }

  loadChats = () => this.#load<ChatSummary[]>("/api/conversations", (chats) => (this.chats = chats));
  loadHistory = () => this.#load<QuickEntry[]>("/api/quick", (entries) => (this.history = entries));
  loadPast = () => {
    const { kind, search, limit } = this.pastFilter;
    const query = new URLSearchParams({ search: search.trim(), limit: String(limit) });
    if (kind) query.set("kind", kind);
    return this.#load<Past>("/api/history", (past) => (this.past = past), `?${query}`);
  };
  /** Shows something else of the history, or more of it. */
  filterPast(change: Partial<Pick<App["pastFilter"], "kind" | "search">> | "more") {
    if (change === "more") this.pastFilter.limit += PAGE;
    else Object.assign(this.pastFilter, { limit: PAGE, ...change });
    return this.loadPast();
  }
  loadSchedules = () => this.#load<Schedule[]>("/api/schedules", (schedules) => (this.schedules = schedules));
  loadNotes = () => this.#load<NoteSummary[]>("/api/notes", (notes) => (this.notes = notes));
  loadNews = () =>
    this.#load<News[]>("/api/notifications", (news) => {
      this.news = news;
      return tidyNotifications(news.map((n) => n.id));
    });

  /** Everything that the start page, the menu and the open history show. Call it after deleting something, which can be in several lists. */
  loadLists = () =>
    Promise.all([
      this.loadChats(),
      this.loadHistory(),
      this.past && this.loadPast(),
      this.loadSchedules(),
      this.loadNotes(),
      this.loadNews(),
    ]);

  /** Notes that the person has seen what is new in these conversations. Open questions stay in the list. */
  async see(ids: string[]) {
    await api("/api/notifications/seen", { method: "POST", body: { ids } });
    await Promise.all([this.loadNews(), this.loadSchedules()]);
  }

  /** Puts what other apps shared into the message box of a new chat. Returns whether there was anything. */
  async receiveShares() {
    const { files, text } = await takeShares(at("/"));
    const draft = this.draft("/new");
    if (text) draft.text = draft.text.trim() ? `${draft.text.trimEnd()}\n${text}` : text;
    void draft.upload(files); // Shows its own errors.
    return files.length > 0 || text !== "";
  }

  setTheme(theme: Theme) {
    this.theme = theme;
    document.documentElement.style.colorScheme = theme === "auto" ? "" : theme;
    localStorage.setItem("theme", theme);
    this.paintFrame();
  }

  setLiveText(on: boolean) {
    this.liveText = on;
    localStorage.setItem("live-text", on ? "on" : "off");
  }

  setPhoneSpeech(on: boolean) {
    this.phoneSpeech = on;
    localStorage.setItem("phone-speech", on ? "on" : "off");
  }

  /** Gives the phone's status bar the colour of the page. */
  paintFrame = () => {
    const { backgroundColor } = getComputedStyle(document.body);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", backgroundColor);
  };

  async install() {
    const result = await this.installPrompt?.prompt();
    if (result) this.installPrompt = null; // Works once.
  }

  /** Shows a link instead of redirecting, so that people see where they are about to sign in. */
  async startSignIn(connector: { id: string; label: string }) {
    const { url } = await api<{ url: string }>(`/api/connectors/${connector.id}/sign-in`, { method: "POST" });
    const { host, protocol } = new URL(url);
    if (!["https:", "http:"].includes(protocol))
      throw new Error("The server sent an invalid sign-in address");
    this.signIn = { label: connector.label, url, host };
  }
}

export const app = new App();
