import { at } from "./at.ts";

export const size = (n: number) =>
  n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} KB` : `${(n / 1e6).toFixed(1)} MB`;

export const when = (date: string) =>
  new Date(date).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

/** A time in the near future or past: only the hour for today, and the weekday within a week. */
export function soon(date: string, now = new Date()) {
  const then = new Date(date);
  const time = then.toLocaleTimeString([], { timeStyle: "short" });
  const day = (d: Date) => Math.round(new Date(d).setHours(0, 0, 0, 0) / 86_400_000);
  const days = day(then) - day(now);
  if (days === 0) return `today, ${time}`;
  if (days === 1) return `tomorrow, ${time}`;
  return days > 1 && days < 7 ? `${then.toLocaleDateString([], { weekday: "long" })}, ${time}` : when(date);
}

export function duration(seconds: number) {
  const s = Math.max(0, Math.round(seconds));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

export const isImage = (mime = "") => /^image\/(png|jpeg|gif|webp)$/.test(mime);

export const downloadUrl = (id: string) => at(`/api/files/${id}/content`);

/** Heads the chat list with Today, Yesterday and so on. */
export function dayGroup(date: string, now = new Date()) {
  const midnight = new Date(now).setHours(0, 0, 0, 0);
  const days = Math.ceil((midnight - new Date(date).getTime()) / 86_400_000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return days <= 7 ? "Last 7 days" : "Earlier";
}

/** "Chrome on Windows" instead of the browser's full signature. */
export function browserName(agent: string) {
  const browser = [
    ["Edg", "Edge"],
    ["OPR", "Opera"],
    ["Firefox", "Firefox"],
    ["Chrome", "Chrome"],
    ["Safari", "Safari"],
  ].find(([mark]) => agent.includes(mark));
  const system = [
    ["Windows", "Windows"],
    ["Android", "Android"],
    ["iPhone", "iPhone"],
    ["iPad", "iPad"],
    ["Mac OS", "Mac"],
    ["Linux", "Linux"],
  ].find(([mark]) => agent.includes(mark));
  if (!browser) return agent || "Unknown browser";
  return system ? `${browser[1]} on ${system[1]}` : browser[1];
}

/** A tool's arguments, for people to read. */
export function inputLines(input: unknown) {
  return Object.entries((input ?? {}) as Record<string, unknown>).map(([name, value]) => ({
    name,
    value: typeof value === "string" ? value : JSON.stringify(value, null, 2),
  }));
}

// What the built-in tools do, while they run and after. Other tools are shown by their name.
const TOOLS: Record<string, [string, string, string]> = {
  create_document: ["Writing", "Wrote", "a document"],
  create_spreadsheet: ["Building", "Built", "a spreadsheet"],
  create_presentation: ["Designing", "Designed", "a presentation"],
  read_file: ["Reading", "Read", "a file"],
  web_search: ["Searching", "Searched", "the web"],
  read_web_page: ["Reading", "Read", "a web page"],
  home_devices: ["Checking", "Checked", "the home"],
  home_control: ["Controlling", "Controlled", "the home"],
  schedule_task: ["Scheduling", "Scheduled", "a task"],
  list_scheduled_tasks: ["Looking through", "Looked through", "the scheduled tasks"],
  change_scheduled_task: ["Changing", "Changed", "a scheduled task"],
  delete_scheduled_task: ["Deleting", "Deleted", "a scheduled task"],
  list_notes: ["Looking through", "Looked through", "the notes"],
  read_note: ["Reading", "Read", "a note"],
  change_note: ["Changing", "Changed", "a note"],
  list_files: ["Looking through", "Looked through", "the files"],
};

export function describeTool(name: string, input?: unknown, finished = false) {
  const known = TOOLS[name];
  // Connector tools are named connector_1a2b3c__tool, so that two servers can offer the same tool.
  if (!known) {
    const label = name.replace(/_[0-9a-f]{6}__/, ": ").replaceAll("_", " ");
    return finished ? `Used ${label}` : `Using ${label}`;
  }
  const verb = known[finished ? 1 : 0];
  const { filename, query, url } = (input ?? {}) as Record<string, unknown>;
  if (typeof query === "string") return `${verb} the web for “${query}”`;
  if (typeof url === "string" && URL.canParse(url)) return `${verb} ${new URL(url).hostname}`;
  return `${verb} ${typeof filename === "string" ? filename : known[2]}`;
}
