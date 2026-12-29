import { api, ApiError, type ChatSummary, type Config, type FileInfo } from "./api.ts";

export type Attachment = { key: string; name: string; id?: string };

/** What someone is about to send. It survives a visit to another page. */
class Draft {
  text = $state("");
  files = $state<Attachment[]>([]);
  model = $state("");

  attach(file: FileInfo) {
    if (!this.files.some((f) => f.id === file.id))
      this.files.push({ key: file.id, name: file.name, id: file.id });
  }

  remove(key: string) {
    this.files = this.files.filter((f) => f.key !== key);
  }

  async upload(files: Iterable<File>) {
    const one = async (file: File) => {
      const key = Math.random().toString(36);
      this.files.push({ key, name: file.name });
      try {
        const path = `/api/files?filename=${encodeURIComponent(file.name)}`;
        const { id } = await api<FileInfo>(path, { method: "POST", file });
        const entry = this.files.find((f) => f.key === key);
        if (entry) entry.id = id;
      } catch (error) {
        this.remove(key);
        app.fail(error, file.name);
      }
    };
    await Promise.all([...files].map(one));
  }
}

class App {
  config = $state.raw<Config | null>(null);
  chats = $state.raw<ChatSummary[]>([]);
  toast = $state("");
  signIn = $state.raw<{ label: string; url: string; host: string } | null>(null);
  /** The page of the chat that was open last. */
  chatPath = $state("/");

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

  loadChats = async () => {
    this.chats = await api<ChatSummary[]>("/api/conversations");
  };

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
