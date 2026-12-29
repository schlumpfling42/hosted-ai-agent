import { api, type Block, type Conversation, type RunEvent, type ToolCall, type ToolResult } from "./api.ts";
import { app } from "./app.svelte.ts";

export type Item =
  | { kind: "user"; blocks: Block[] }
  | { kind: "answer"; text: string }
  | { kind: "call"; call: ToolCall; result?: ToolResult }
  | { kind: "notice"; text: string; signIn?: { id: string; label: string } }
  | { kind: "error"; text: string };

/** One open chat: what it shows, and the run that it follows. */
export class Chat {
  readonly id: string;
  items = $state<Item[]>([]);
  runId = $state<string | null>(null);
  thinking = $state(false);

  #source: EventSource | null = null;
  #text = "";
  #frame = 0;

  constructor(conversation: Conversation) {
    this.id = conversation.id;
    this.#show(conversation);
  }

  #show({ messages, run_id }: Conversation) {
    this.items = [];
    // A run in progress replays its events from the start, so show only what came before it.
    const shown = run_id ? messages.slice(0, messages.findLastIndex((m) => m.role === "user") + 1) : messages;
    for (const { role, blocks } of shown) {
      if (role === "user") {
        this.items.push({ kind: "user", blocks });
        continue;
      }
      for (const block of blocks) {
        if (block.type === "text") this.items.push({ kind: "answer", text: block.text });
        if (block.type === "tool_call") this.items.push({ kind: "call", call: block });
        if (block.type === "tool_result") this.#finishCall(block);
      }
    }
    if (run_id) this.#follow(run_id);
  }

  async send(text: string, files: { id: string; name: string }[]) {
    const { run_id } = await postMessage(this.id, text, files);
    const attached = files.map((f): Block => ({ type: "file", file_id: f.id, name: f.name }));
    this.items.push({ kind: "user", blocks: [...attached, { type: "text", text }] });
    this.#follow(run_id);
  }

  async stop() {
    if (this.runId) await api(`/api/runs/${this.runId}/stop`, { method: "POST" });
  }

  /** Stops following. The run itself goes on. */
  close = () => {
    cancelAnimationFrame(this.#frame);
    this.#frame = 0;
    this.#text = "";
    this.#source?.close();
    this.#source = null;
    this.runId = null;
    this.thinking = false;
  };

  #follow(runId: string) {
    this.close();
    this.runId = runId;
    const source = (this.#source = new EventSource(`/api/runs/${runId}/events`));
    source.onmessage = ({ data }) => this.#handle(JSON.parse(data));
    source.onerror = () => {
      // The browser reconnects by itself, unless the server answered that the run is gone.
      if (source.readyState !== EventSource.CLOSED || this.#source !== source) return;
      this.close();
      app.act(async () => this.#show(await api<Conversation>(`/api/conversations/${this.id}`)));
    };
  }

  #handle(event: RunEvent) {
    this.thinking = event.type === "thinking";
    if (event.type === "thinking") return;
    if (event.type === "text") {
      this.#text += event.text;
      // Drawing once per frame keeps long answers smooth.
      this.#frame ||= requestAnimationFrame(this.#draw);
      return;
    }
    this.#draw();
    if (event.type === "tool_start") this.items.push({ kind: "call", call: event });
    if (event.type === "tool_end") this.#finishCall(event);
    if (event.type === "connector") {
      const signIn = event.kind === "sign_in" ? { id: event.connector_id, label: event.label } : undefined;
      this.items.push({ kind: "notice", text: `${event.label} was left out. ${event.message}`, signIn });
    }
    if (event.type === "done") {
      if (event.error) this.items.push({ kind: "error", text: event.error });
      if (event.status === "stopped") this.items.push({ kind: "notice", text: "Stopped." });
      this.close();
      app.act(app.loadChats);
    }
  }

  #draw = () => {
    cancelAnimationFrame(this.#frame);
    this.#frame = 0;
    if (!this.#text) return;
    const last = this.items.at(-1);
    if (last?.kind === "answer") last.text += this.#text;
    else this.items.push({ kind: "answer", text: this.#text });
    this.#text = "";
  };

  #finishCall(result: ToolResult) {
    const item = this.items.findLast((i) => i.kind === "call" && i.call.id === result.id);
    if (item?.kind === "call") item.result = result;
  }
}

export function postMessage(chatId: string, text: string, files: { id: string }[]) {
  const body = { text, file_ids: files.map((f) => f.id) };
  return api<{ run_id: string }>(`/api/conversations/${chatId}/messages`, { method: "POST", body });
}
