import { lexer, type Token, type Tokens } from "marked";
import { api, ApiError, type Note } from "./api.ts";

/** Reads Markdown. A code block that is marked as Markdown is a section of its own, and not code. */
export function parse(source: string): Token[] {
  const tokens = lexer(source, { gfm: true, breaks: true });
  for (const token of tokens) if (isSection(token)) token.tokens = parse(token.text);
  return tokens;
}

export const isSection = (token: Token): token is Tokens.Code & { tokens?: Token[] } =>
  token.type === "code" && /^(md|markdown)$/i.test(token.lang?.trim() ?? "");

/** The server opens no larger ones. */
const MAX_NOTE = 400_000;

/** Whether the app can open the file instead of only downloading it. The size isn't always known. */
export const isNote = (name: string, size = 0) => /\.(md|markdown)$/i.test(name) && size <= MAX_NOTE;

/** The boxes in a text that can be ticked, in the order in which they appear. */
export function boxes(tokens: Token[]): Tokens.Checkbox[] {
  return tokens.flatMap((token) => {
    if (token.type === "checkbox") return [token as Tokens.Checkbox];
    if (token.type === "list") return (token as Tokens.List).items.flatMap((item) => boxes(item.tokens));
    return "tokens" in token && token.tokens ? boxes(token.tokens) : [];
  });
}

const ticks = (source: string) => boxes(parse(source)).map((box) => box.checked);

const BOX = /^((?:[ \t]|>|[-*+][ \t]|\d+[.)][ \t])*(?:[-*+]|\d+[.)])[ \t]+\[)([ xX])(?=\][ \t])/gm;

/** Ticks or unticks one box, and leaves the rest of the text as it is. Returns null if that can't be done. */
export function toggle(source: string, index: number): string | null {
  const before = ticks(source);
  if (index >= before.length) return null;
  const wanted = before.map((ticked, i) => (i === index) !== ticked).join();
  // Something in a code block looks like a box too, so see which change has the right effect.
  const found = [...source.matchAll(BOX)];
  for (const match of [...found.slice(index), ...found.slice(0, index)]) {
    const at = match.index + match[1].length;
    const changed = source.slice(0, at) + (match[2] === " " ? "x" : " ") + source.slice(at + 1);
    if (ticks(changed).join() === wanted) return changed;
  }
  return null;
}

/** Puts one more thing to do after the last one, or at the end. */
export function addItem(source: string, text: string): string {
  const lines = source.trimEnd().split("\n");
  const count = ticks(source).length;
  const item = `- [ ] ${text.replace(/\s+/g, " ").trim()}`;
  const last = lines.findLastIndex((line) => /^([-*+]|\d+[.)])[ \t]+\[[ xX]\][ \t]/.test(line));
  if (last >= 0) {
    let end = last + 1;
    while (end < lines.length && /^[ \t]+\S/.test(lines[end])) end++;
    const marker = lines[last].match(/^[-*+]/)?.[0];
    const added = [...lines.slice(0, end), marker ? marker + item.slice(1) : item, ...lines.slice(end)];
    const result = `${added.join("\n")}\n`;
    if (ticks(result).length === count + 1) return result;
  }
  const start = source.trimEnd();
  return `${start}${start ? "\n\n" : ""}${item}\n`;
}

/** Saves a change. If the note was changed elsewhere, makes the same change to the newest version. */
export async function change(note: Note, edit: (text: string) => string | null): Promise<Note> {
  const path = `/api/notes/${note.id}`;
  for (let tries = 0; ; tries++) {
    const text = edit(note.text);
    if (text === null) return note;
    try {
      return await api<Note>(path, { method: "PUT", body: { text, version: note.version } });
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 409) || tries === 3) throw error;
      note = await api<Note>(path);
    }
  }
}

/** Ticks or unticks the box that has this text, also if it has moved in the meantime. */
export function setTick(source: string, index: number, label: string, ticked: boolean): string | null {
  const all = labels(source);
  const at = all[index]?.label === label ? index : all.findIndex((box) => box.label === label);
  return at < 0 || all[at].ticked === ticked ? null : toggle(source, at);
}

/** What is written next to each box. */
export function labels(source: string): { label: string; ticked: boolean }[] {
  const items = (tokens: Token[]): Tokens.ListItem[] =>
    tokens.flatMap((token) => {
      if (token.type === "list")
        return (token as Tokens.List).items.flatMap((item) => [
          ...(boxes(item.tokens.filter((t) => t.type !== "list")).length ? [item] : []),
          ...items(item.tokens),
        ]);
      return "tokens" in token && token.tokens ? items(token.tokens) : [];
    });
  return items(parse(source)).map((item) => ({
    label: item.text.split("\n")[0].replace(/^\[[ xX]\]\s+/, ""),
    ticked: item.checked === true,
  }));
}

/** One line of a note while someone edits it. The signs that format it are kept out of their way. */
export type Line = {
  kind: "heading" | "task" | "item" | "text" | "raw" | "blank";
  /** What comes before the text and after it, such as "- " or "**". */
  before: string;
  text: string;
  after: string;
  /** Only for a task. */
  ticked: boolean;
};

const ITEM = /^((?:[ \t]|>)*(?:[-*+]|\d+[.)])[ \t]+)(?:\[([ xX])\][ \t]+)?(.*)$/;

/** Code and tables stay in one piece, as they are written. */
export function toLines(source: string): Line[] {
  const lines: Line[] = [];
  let fence = "";
  let table = false;
  for (const text of source.replace(/\n+$/, "").split("\n")) {
    const line: Line = { kind: "text", before: "", text, after: "", ticked: false };
    const mark = text.match(/^\s*(`{3,}|~{3,})/)?.[1];
    const row = !fence && text.trimStart().startsWith("|");
    if (fence || (row && table)) {
      lines[lines.length - 1].text += `\n${text}`;
      if (fence && mark?.startsWith(fence) && text.trim() === mark) fence = "";
      continue;
    }
    table = row;
    if (mark || row) {
      fence = mark ?? "";
      lines.push({ ...line, kind: "raw" });
      continue;
    }
    const heading = text.match(/^(#{1,6}[ \t]+)(.*)$/);
    const item = text.match(ITEM);
    if (!text.trim()) line.kind = "blank";
    else if (heading) Object.assign(line, { kind: "heading", before: heading[1], text: heading[2] });
    else if (item) {
      const [, before, box, rest] = item;
      const kind = box === undefined ? "item" : "task";
      Object.assign(line, { kind, before, text: rest, ticked: box !== undefined && box !== " " });
    } else {
      const bold = text.match(/^\*\*([^*]+)\*\*(:?)$/);
      if (bold) Object.assign(line, { kind: "heading", before: "**", text: bold[1], after: `**${bold[2]}` });
    }
    lines.push(line);
  }
  return lines;
}

/** Lines that were emptied are gone. */
export function fromLines(lines: Line[]): string {
  const text = lines
    .filter((line) => line.kind === "blank" || line.text.trim())
    .map(({ kind, before, text, after, ticked }) => {
      const box = kind === "task" ? (ticked ? "[x] " : "[ ] ") : "";
      return before + box + text + after;
    })
    .join("\n")
    .trimEnd();
  return text && `${text}\n`;
}

/** An empty line of the same kind, for when someone presses Enter. */
export const nextLine = ({ kind, before }: Line): Line => {
  const list = kind === "task" || kind === "item";
  return { kind: list ? kind : "text", before: list ? before : "", text: "", after: "", ticked: false };
};
