export type FileInfo = { id: string; name: string; size: number };
export type StoredFile = FileInfo & { origin: string; created_at: string };

export type ToolCall = { id: string; name: string; input: unknown };
export type ToolResult = { id: string; text: string; is_error: boolean; files?: FileInfo[] };
export type Block =
  | { type: "text"; text: string }
  | { type: "file"; file_id: string; name: string }
  | ({ type: "tool_call" } & ToolCall)
  | ({ type: "tool_result" } & ToolResult);

export type ChatSummary = { id: string; title: string; model_id: string };
export type Conversation = ChatSummary & {
  messages: { id: string; role: "user" | "assistant" | "tool"; blocks: Block[] }[];
  run_id: string | null;
};

export type RunEvent =
  | { type: "text" | "thinking"; text: string }
  | ({ type: "tool_start" } & ToolCall)
  | ({ type: "tool_end" } & ToolResult)
  | { type: "connector"; connector_id: string; label: string; kind: "sign_in" | "error"; message: string }
  | { type: "done"; status: "done" | "stopped" | "error"; error: string | null };

export type Connector = {
  id: string;
  label: string;
  enabled: boolean;
  shared: boolean;
  url: string | null;
  uses_oauth: boolean;
  status: "none" | "signed_in" | "expired";
};

export type Config = { models: { id: string; label: string }[]; default_model: string };
export type LoginSession = { id: string; user_agent: string; current: boolean; last_seen_at: string };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

type Options = { method?: string; body?: unknown; file?: File };

export async function api<T = void>(path: string, { method = "GET", body, file }: Options = {}): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: file ?? (body ? JSON.stringify(body) : undefined),
  });
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({ detail: null }));
    const message = typeof detail === "string" ? detail : `The request failed (${response.status})`;
    throw new ApiError(response.status, message);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
