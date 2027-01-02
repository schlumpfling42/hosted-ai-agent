import { untrack } from "svelte";
import {
  api,
  ApiError,
  type Approval,
  type Block,
  type ChatSummary,
  type Conversation,
  type Decision,
  type Question,
  type RunEvent,
  type ToolCall,
  type ToolResult,
} from "./api.ts";
import { app, type Attachment } from "./app.svelte.ts";
import { at } from "./at.ts";
import { describeTool } from "./format.ts";
import { setTick } from "./notes.ts";

/** Times are the server's clock in seconds. They are only known for runs that were followed live. */
type Span = { from?: number; to?: number };

/** `stored` is the text that the server has, and where. It is unknown for an answer that has just come in. */
export type Answer = {
  kind: "answer";
  text: string;
  stored?: { message: string; block: number; text: string };
};

type Item =
  | { kind: "user"; blocks: Block[] }
  | Answer
  | ({ kind: "thought"; text: string } & Span)
  | ({ kind: "call"; call: ToolCall; result?: ToolResult; approval?: Approval; stopped?: boolean } & Span)
  | { kind: "notice"; text: string; signIn?: { id: string; label: string } }
  | { kind: "error"; text: string };

export type Mood = "idle" | "thinking" | "working" | "writing" | "happy";

/** What the agent is doing right now. `since` is this browser's clock in milliseconds. */
type Activity = { mood: Mood; label: string; since: number; detail?: string };

/** One chat: what it shows, and the run that it follows. A new chat has no id until its first message. */
export class Chat {
  id = $state<string | null>(null);
  title = $state("New chat");
  modelId = $state("");
  items = $state<Item[]>([]);
  runId = $state<string | null>(null);
  activity = $state.raw<Activity | null>(null);
  /** The agent has just finished an answer. */
  finished = $state(false);
  /** What the agent wants to know before it goes on. Only in a quick prompt. */
  question = $state.raw<Question | null>(null);

  /** Something was added that the person may not have seen. See `onScreen`. */
  news = $state(false);

  /** The agent has asked for permission. */
  waiting = $derived(this.items.some((i) => i.kind === "call" && i.approval));

  /** The server is being told that this was seen. */
  telling = false;

  #source: EventSource | null = null;
  #text = "";
  #frame = 0;
  #skew = Infinity;
  #saving: Promise<unknown> = Promise.resolve();

  /** A quick prompt gets one answer, and is then in the history instead of the chat list. */
  constructor(
    conversation?: Conversation,
    readonly quick = false,
    /** Brings the list up to date that this chat is in. */
    readonly reload: () => Promise<void> = quick ? app.loadHistory : app.loadChats,
  ) {
    if (conversation) this.#show(conversation);
  }

  get busy() {
    return this.activity !== null;
  }

  #show({ id, title, model_id, messages, run_id, note, unread }: Conversation) {
    this.id = id;
    this.title = title;
    this.modelId = model_id;
    const items: Item[] = [];
    // A run in progress replays its events from the start, so show only what came before it.
    // A quick prompt has only one run, and what the person answered in it is a message too.
    const start = this.quick ? 0 : messages.findLastIndex((m) => m.role === "user");
    const shown = run_id ? messages.slice(0, start + 1) : messages;
    for (const { id: message, role, blocks } of shown) {
      if (role === "user") {
        items.push({ kind: "user", blocks });
        continue;
      }
      for (const [index, block] of blocks.entries()) {
        if (block.type === "text") {
          const { text } = block;
          items.push({ kind: "answer", text, stored: { message, block: index, text } });
        }
        if (block.type === "tool_call") items.push({ kind: "call", call: block });
        if (block.type === "tool_result") finishCall(items, block);
      }
    }
    stopCalls(items);
    // Without an answer at the end, the note says why, such as an error that happened while nobody was looking.
    if (!this.quick && !run_id && note && messages.at(-1)?.role !== "assistant")
      items.push({ kind: "notice", text: note });
    this.items = items.flatMap(asConversation);
    if (unread) this.news = true;
    if (run_id) this.#follow(run_id);
  }

  /** Catches up with what happened while this chat was not on screen. */
  async refresh() {
    if (!this.id || this.busy) return;
    const conversation = await api<Conversation>(`/api/conversations/${this.id}`);
    if (!this.busy) this.#show(conversation);
  }

  /** Shows the message at once, and takes it back if it can't be sent. */
  async send(text: string, files: Attachment[], onCreated: (id: string) => unknown) {
    const attached = files.map((f): Block => ({ type: "file", file_id: f.id!, name: f.name, mime: f.mime }));
    const blocks: Block[] = text.trim() ? [...attached, { type: "text", text }] : attached;
    this.items.push({ kind: "user", blocks });
    this.#act("thinking", "Sending");
    let created: string | null = null;
    try {
      if (!this.id) {
        const body = { model_id: this.modelId, quick: this.quick };
        created = (await api<ChatSummary>("/api/conversations", { method: "POST", body })).id;
      }
      const id = this.id ?? created!;
      const time_zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      const body = { text, file_ids: files.map((f) => f.id), time_zone };
      const { run_id } = await api<{ run_id: string }>(`/api/conversations/${id}/messages`, {
        method: "POST",
        body,
      });
      this.id = id;
      this.#follow(run_id);
    } catch (error) {
      this.items.pop();
      this.activity = null;
      if (created) await api(`/api/conversations/${created}`, { method: "DELETE" }).catch(() => {});
      throw error;
    }
    if (this.quick) return;
    if (created) {
      this.title = (text.trim() || files[0].name).replace(/\s+/g, " ").slice(0, 80);
      remember(this);
      await onCreated(created);
    }
    await app.loadChats();
  }

  /** Ticks a box in an answer. It shows at once, and is saved after the ones before it. */
  tick(answer: Answer, label: string, index: number, ticked: boolean) {
    const edit = (text: string) => setTick(text, index, label, ticked);
    answer.text = edit(answer.text) ?? answer.text;
    this.#saving = this.#saving.then(async () => {
      try {
        for (let tries = 0; ; tries++) {
          if (!answer.stored || tries) answer.stored = await this.#find(answer);
          const { message, block, text } = answer.stored;
          const after = edit(text);
          if (after === null) break;
          try {
            const path = `/api/conversations/${this.id}/messages/${message}/ticks`;
            await api(path, { method: "PUT", body: { block, before: text, after } });
            answer.stored = { message, block, text: after };
            if (tries) answer.text = after; // With what was ticked elsewhere.
            break;
          } catch (error) {
            // Another device may have ticked something else.
            if (!(error instanceof ApiError && error.status === 409) || tries === 2) throw error;
          }
        }
      } catch (error) {
        if (answer.stored) answer.text = answer.stored.text;
        app.fail(error);
      }
    });
  }

  /** Where the server has this answer, and what it looks like there now. */
  async #find(answer: Answer): Promise<NonNullable<Answer["stored"]>> {
    const { messages } = await api<Conversation>(`/api/conversations/${this.id}`);
    const bare = (text: string) => text.replace(/\[[xX]\]/g, "[ ]").trim();
    for (const { id: message, role, blocks } of messages.toReversed()) {
      if (role !== "assistant" || (answer.stored && answer.stored.message !== message)) continue;
      for (const [index, block] of blocks.entries()) {
        if (block.type === "text" && bare(block.text) === bare(answer.text))
          return { message, block: index, text: block.text };
      }
    }
    throw new Error("This answer isn't stored, so nothing can be ticked in it.");
  }

  async stop() {
    if (this.runId) await api(`/api/runs/${this.runId}/stop`, { method: "POST" });
  }

  async answer(approval: Approval, decision: Decision) {
    await api(`/api/runs/${this.runId}/approvals/${approval.approval_id}`, {
      method: "POST",
      body: { decision },
    });
  }

  async reply(text: string) {
    await api(`/api/runs/${this.runId}/questions/${this.question!.question_id}`, {
      method: "POST",
      body: { text },
    });
  }

  /** Stops following. The run itself goes on. */
  close = () => {
    this.#draw(true);
    this.#source?.close();
    this.#source = null;
    this.runId = null;
    this.activity = null;
    this.question = null;
  };

  #follow(runId: string) {
    this.close();
    this.runId = runId;
    this.finished = false;
    this.#skew = Infinity;
    this.#act("thinking", "Getting started");
    const source = (this.#source = new EventSource(at(`/api/runs/${runId}/events`)));
    source.onmessage = ({ data }) => this.#handle(JSON.parse(data));
    source.onerror = () => {
      // The browser reconnects by itself, unless the server answered that the run is gone.
      if (source.readyState !== EventSource.CLOSED || this.#source !== source) return;
      this.close();
      app.act(() => this.refresh());
    };
  }

  #act(mood: Mood, label: string, at?: number) {
    if (this.activity?.label === label) return;
    this.activity = { mood, label, since: at ? at * 1000 + this.#skew : Date.now() };
  }

  #handle(event: RunEvent) {
    // The least delay seen so far tells how far the server's clock is from this one.
    this.#skew = Math.min(this.#skew, Date.now() - event.at * 1000);
    const { items } = this;

    if (event.type === "thinking") {
      this.#draw(true);
      const last = items.at(-1);
      if (last?.kind === "thought" && !last.to) last.text += event.text;
      else items.push({ kind: "thought", text: event.text, from: event.at });
      this.#act("thinking", "Thinking", event.at);
      return;
    }
    const thought = items.at(-1);
    if (thought?.kind === "thought" && !thought.to) thought.to = event.at;

    if (event.type === "text") {
      this.#text += event.text;
      this.#frame ||= requestAnimationFrame(() => this.#draw());
      this.#act("writing", "Writing", event.at);
      return;
    }
    this.#draw(true);
    // A question shows up as part of the conversation, not as a tool.
    if ("name" in event && event.name === ASK_USER) return;
    if (event.type === "question") {
      if (!event.written) items.push({ kind: "answer", text: event.text });
      this.question = event;
      this.news = true;
      this.#act("idle", "Waiting for your answer", event.at);
    }
    if (event.type === "question_done") {
      this.question = null;
      if (event.answer) items.push(said(event.answer));
      this.#act("thinking", "Thinking", event.at);
    }
    if (event.type === "tool_draft") {
      this.#act("working", describeTool(event.name), event.at);
      const detail = event.size ? `${event.size.toLocaleString()} characters` : undefined;
      this.activity = { ...this.activity!, detail };
    }
    if (event.type === "tool_start") {
      items.push({ kind: "call", call: event, from: event.at });
      this.#act("working", describeTool(event.name, event.input), event.at);
    }
    if (event.type === "approval") {
      const item = findCall(items, event.id);
      if (item) item.approval = event;
      this.news = true;
      this.#act("idle", "Waiting for your answer", event.at);
    }
    if (event.type === "approval_done") {
      const item = items.find((i) => i.kind === "call" && i.approval?.approval_id === event.approval_id);
      if (item?.kind === "call") {
        item.approval = undefined;
        if (!this.waiting) this.#act("working", describeTool(item.call.name, item.call.input), event.at);
      }
    }
    if (event.type === "tool_end") {
      finishCall(items, event, event.at);
      if (this.waiting) this.#act("idle", "Waiting for your answer", event.at);
      else if (items.every((i) => i.kind !== "call" || i.result || i.stopped)) {
        this.#act("thinking", "Looking at the result", event.at);
      }
    }
    if (event.type === "connector") {
      const signIn = event.kind === "sign_in" ? { id: event.connector_id, label: event.label } : undefined;
      items.push({ kind: "notice", text: `${event.label} was left out. ${event.message}`, signIn });
    }
    if (event.type === "done") {
      stopCalls(items);
      if (event.error) items.push({ kind: "error", text: event.error });
      if (event.status === "stopped") items.push({ kind: "notice", text: event.note ?? "Stopped." });
      this.close();
      this.finished = event.status === "done";
      this.news = true;
      setTimeout(() => (this.finished = false), 2500);
      app.act(this.reload);
      const scheduled = (i: Item) => i.kind === "call" && i.call.name.includes("schedule");
      if (items.some(scheduled)) app.act(app.loadSchedules);
    }
  }

  /** Lets text flow in evenly, a little in each frame, instead of in the bursts that it arrives in. */
  #draw(all = false) {
    cancelAnimationFrame(this.#frame);
    this.#frame = 0;
    if (!this.#text) return;
    let count = all ? this.#text.length : Math.ceil(this.#text.length / 8);
    if (/[\uD800-\uDBFF]/.test(this.#text[count - 1])) count++;
    const part = this.#text.slice(0, count);
    this.#text = this.#text.slice(count);
    const last = this.items.at(-1);
    if (last?.kind === "answer") last.text += part;
    else this.items.push({ kind: "answer", text: part });
    if (this.#text) this.#frame = requestAnimationFrame(() => this.#draw());
  }
}

/**
 * For an effect of whatever draws the chat. While the chat is on screen, what is new in it counts as seen, and the server
 * sends no notification about it.
 */
export function onScreen(chat: Chat) {
  const { news } = chat;
  const listed = app.news.some((n) => n.id === chat.id);
  const look = () => {
    if (document.visibilityState !== "visible" || !chat.id) return;
    if (news) {
      chat.news = false;
      chat.telling = true;
      app
        .see([chat.id])
        .catch(() => {})
        .finally(() => (chat.telling = false));
    } else if (listed && !chat.telling) {
      chat.refresh().catch(() => {}); // It went on somewhere else, such as on another device.
    }
  };
  untrack(look);
  document.addEventListener("visibilitychange", look);
  return () => document.removeEventListener("visibilitychange", look);
}

const ASK_USER = "ask_user";
const said = (text: string): Item => ({ kind: "user", blocks: [{ type: "text", text }] });

/** Shows a stored question and its answer the way that they looked when they were new. */
function asConversation(item: Item): Item[] {
  if (item.kind !== "call" || item.call.name !== ASK_USER) return [item];
  const { call, result } = item;
  if (result?.is_error) return [];
  const text = String((call.input as { question?: unknown }).question ?? "");
  return [{ kind: "answer", text }, ...(result ? [said(result.text)] : [])];
}

function findCall(items: Item[], id: string) {
  const item = items.findLast((i) => i.kind === "call" && i.call.id === id);
  return item?.kind === "call" ? item : undefined;
}

function finishCall(items: Item[], result: ToolResult, at?: number) {
  const item = findCall(items, result.id);
  if (!item) return;
  item.result = result;
  item.to = at;
}

/** Nothing works on these any more: their run is over, and a later one doesn't go on with them. */
function stopCalls(items: Item[]) {
  for (const item of items) if (item.kind === "call" && !item.result) item.stopped = true;
}

// Chats that were opened before, so that going back to one is instant.
const known = new Map<string, Chat>();

export const recall = (id: string) => known.get(id);
export const forget = (id: string) => known.delete(id);
export function remember(chat: Chat) {
  known.set(chat.id!, chat);
  return chat;
}
