import { expect, test } from "vitest";
import { browserName, dayGroup, describeTool, duration } from "./format.ts";

test("groups chats by day", () => {
  const now = new Date(2026, 11, 29, 9);
  const at = (day: number, hour: number) => dayGroup(new Date(2026, 11, day, hour).toISOString(), now);
  expect([at(29, 0), at(28, 23), at(28, 1), at(22, 12), at(1, 0)]).toEqual([
    "Today",
    "Yesterday",
    "Yesterday",
    "Last 7 days",
    "Earlier",
  ]);
});

test("describes tools in words", () => {
  expect(describeTool("create_document", { filename: "plan" })).toBe("Writing plan");
  expect(describeTool("web_search", { query: "fado" }, true)).toBe("Searched the web for “fado”");
  expect(describeTool("read_web_page", { url: "https://example.com/a" })).toBe("Reading example.com");
  expect(describeTool("read_file", {}, true)).toBe("Read a file");
  expect(describeTool("notes_1a2b3c__add_note")).toBe("Using notes: add note");
});

test("names browsers and durations", () => {
  const edge = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0 Safari/537.36 Edg/140.0";
  expect(browserName(edge)).toBe("Edge on Windows");
  expect(duration(75)).toBe("1 min 15 s");
});
