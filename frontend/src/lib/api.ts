import { at } from "./at.ts";

type FileInfo = { id: string; name: string; size: number };
export type StoredFile = FileInfo & { mime: string; origin: string; created_at: string };

/** A Markdown file, which people can read and change in the app. */
export type NoteSummary = {
  id: string;
  name: string;
  title: string;
  /** The agent made it. */
  generated: boolean;
  changed_at: string;
  /** Changes with the text. */
  version: string;
  /** How many boxes are ticked, and how many are not. */
  done: number;
  open: number;
  /** The first thing that is still to do. */
  next: string;
};
export type Note = NoteSummary & { text: string };

export type ToolCall = { id: string; name: string; input: unknown };
export type ToolResult = {
  id: string;
  text: string;
  is_error: boolean;
  denied?: boolean;
  files?: FileInfo[];
};
export type Block =
  | { type: "text"; text: string }
  | { type: "file"; file_id: string; name: string; mime: string }
  | ({ type: "tool_call" } & ToolCall)
  | ({ type: "tool_result" } & ToolResult);

export type ChatSummary = {
  id: string;
  title: string;
  model_id: string;
  updated_at: string;
  /** The agent is working on an answer right now. */
  running: boolean;
  /** It has asked something, and waits for the answer. */
  waiting: boolean;
  quick: boolean;
  /** What came of it. In a chat, how the newest answer begins. */
  note: string;
  /** There is something in it that this person hasn't seen. */
  unread: boolean;
};
/** A quick prompt in the history, or a result of a scheduled task. */
export type QuickEntry = ChatSummary & {
  outcome: "running" | "done" | "stopped" | "error";
  created_at: string;
  /** How many files go when it is deleted. */
  files: number;
};

/** Anything in the history. `at` is when a chat last went on, or when something else was started or made. */
export type PastEntry = { at: string } & (
  | ({ kind: "file" } & StoredFile)
  | ({
      kind: "chat" | "quick" | "scheduled";
      /** The page that shows it. */
      path: string;
      files: number;
      /** It has no messages, such as a run of a scheduled task that was missed. */
      empty: boolean;
    } & ChatSummary &
      Partial<Pick<QuickEntry, "outcome">>)
);
export type Past = {
  entries: PastEntry[];
  /** There are older ones. */
  more: boolean;
};

/** Something that this person hasn't seen, or a question that is still open. `id` is that of the conversation. */
export type News = {
  id: string;
  kind: "chat" | "quick" | "scheduled";
  /** The page that shows it. */
  path: string;
  title: string;
  note: string;
  waiting: boolean;
  failed: boolean;
  updated_at: string;
};

export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
export type Day = (typeof DAYS)[number];
/** Every day at `times`, unless one of the others is set. */
export type Timing = { times: string[]; days: Day[]; day_of_month: number | null; date: string | null };
export type Schedule = {
  id: string;
  title: string;
  prompt: string;
  timing: Timing;
  time_zone: string;
  paused: boolean;
  /** When the pause ends by itself. */
  paused_until: string | null;
  /** Empty if it is over, or paused without an end. */
  next_run_at: string | null;
  /** The newest first. */
  results: QuickEntry[];
};

export type Conversation = ChatSummary &
  Partial<Pick<QuickEntry, "outcome" | "created_at" | "files">> & {
    messages: { id: string; role: "user" | "assistant" | "tool"; blocks: Block[] }[];
    run_id: string | null;
  };

/**
 * A tool call that has to be allowed first. `connector` and `tool` are set for a connector's tool, and `always` if it can
 * be allowed for good.
 */
export type Approval = {
  approval_id: string;
  note: string;
  connector?: string;
  tool?: string;
  always?: boolean;
};
/** What the agent asks in a quick prompt. `written` means that its text is already in the answer. */
export type Question = { question_id: string; text: string; options: string[]; written: boolean };
export type Decision = "once" | "always" | "deny";

/** `at` is the server's clock in seconds. */
export type RunEvent = { at: number } & (
  | { type: "text" | "thinking"; text: string }
  | { type: "tool_draft"; name: string; size: number }
  | ({ type: "tool_start" } & ToolCall)
  | ({ type: "tool_end" } & ToolResult)
  | ({ type: "approval"; id: string } & Approval)
  | { type: "approval_done"; id: string; approval_id: string }
  | ({ type: "question" } & Question)
  | { type: "question_done"; question_id: string; answer: string | null }
  | { type: "connector"; connector_id: string; label: string; kind: "sign_in" | "error"; message: string }
  | { type: "done"; status: "done" | "stopped" | "error"; error: string | null; note?: string }
);

export type Connector = {
  id: string;
  label: string;
  enabled: boolean;
  shared: boolean;
  /** A plugin that people sign in to, and not an MCP server. */
  plugin: boolean;
  url: string | null;
  uses_oauth: boolean;
  status: "none" | "signed_in" | "expired";
  /** The agent may use these without asking. */
  allowed_tools: string[];
};

export type Config = {
  /** `vision` means that the model can look at pictures. */
  models: { id: string; label: string; vision: boolean }[];
  default_model: string;
  voice: boolean;
  voice_language: string;
  /** Browsers need it to take push messages from this service. */
  push_key: string;
};
export type LoginSession = { id: string; user_agent: string; current: boolean; last_seen_at: string };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

type Options = { method?: string; body?: unknown };

const failure = (status: number, detail: unknown) =>
  new ApiError(status, typeof detail === "string" ? detail : `The request failed (${status})`);

async function check(response: Response) {
  if (response.ok) return;
  const { detail } = await response.json().catch(() => ({ detail: null }));
  throw failure(response.status, detail);
}

export async function api<T = void>(path: string, { method = "GET", body }: Options = {}): Promise<T> {
  const response = await fetch(at(path), {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  await check(response);
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Turns a recording into text. */
export async function transcribe(audio: Blob, signal: AbortSignal): Promise<string> {
  const headers = { "Content-Type": audio.type };
  const response = await fetch(at("/api/speech"), { method: "POST", headers, body: audio, signal });
  await check(response);
  return (await response.json()).text;
}

/** Uploads a file. `fetch` can't report progress, so this uses the older API. */
export function upload(file: File, onprogress: (done: number) => void): Promise<StoredFile> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", at(`/api/files?filename=${encodeURIComponent(file.name)}`));
    request.responseType = "json";
    request.upload.onprogress = (event) => onprogress(event.loaded / (event.total || 1));
    request.onerror = () => reject(new Error("The upload was interrupted"));
    request.onload = () =>
      request.status < 300
        ? resolve(request.response)
        : reject(failure(request.status, request.response?.detail));
    request.send(file);
  });
}
