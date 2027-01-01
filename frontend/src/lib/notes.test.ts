import { expect, test } from "vitest";
import { addItem, fromLines, isNote, labels, nextLine, setTick, toggle, toLines } from "./notes.ts";

const LIST = [
  "# Today",
  "```",
  "- [ ] only code",
  "```",
  "- [ ] One",
  "  - [x] Inside",
  "- [ ] Two",
  "",
  "> 1. [ ] Quoted",
  "",
  "The end",
].join("\n");

test("ticks exactly one box and leaves the rest alone", () => {
  expect(toggle(LIST, 0)).toBe(LIST.replace("[ ] One", "[x] One"));
  expect(toggle(LIST, 1)).toBe(LIST.replace("[x] Inside", "[ ] Inside"));
  expect(toggle(LIST, 3)).toBe(LIST.replace("[ ] Quoted", "[x] Quoted"));
  expect(toggle(LIST, 4)).toBe(null);
  expect(toggle("* [ ] a\n\n* [X] b\n", 1)).toBe("* [ ] a\n\n* [ ] b\n");
});

test("finds the same box again after a change elsewhere", () => {
  expect(labels(LIST).map((l) => l.label)).toEqual(["One", "Inside", "Two", "Quoted"]);
  const longer = LIST.replace("- [ ] One", "- [ ] New\n- [ ] One");
  expect(setTick(longer, 0, "One", true)).toBe(longer.replace("[ ] One", "[x] One"));
  expect(setTick(LIST, 1, "Inside", true)).toBe(null);
  expect(setTick(LIST, 0, "Gone", true)).toBe(null);
});

test("adds to the end of the list", () => {
  expect(addItem("# A\n\n- [ ] One\n  more\n\nThe end\n", " Two\nwords ")).toBe(
    "# A\n\n- [ ] One\n  more\n- [ ] Two words\n\nThe end\n",
  );
  expect(addItem("* [x] One", "Two")).toBe("* [x] One\n* [ ] Two\n");
  expect(addItem("Some text", "Two")).toBe("Some text\n\n- [ ] Two\n");
  expect(addItem("", "Two")).toBe("- [ ] Two\n");
});

test("knows which files it can open", () => {
  expect(["a.md", "B.MD", "a.txt", "md"].map((name) => isNote(name))).toEqual([true, true, false, false]);
  expect([isNote("a.md", 400_000), isNote("a.md", 400_001)]).toEqual([true, false]);
});

test("takes a note apart for editing and puts it together again unchanged", () => {
  const source = `${LIST}\n\n**Later**\n1. One\n* **Bold** start\n\n| A | B |\n|---|---|\n| 1 | 2 |\nmore\n`;
  const lines = toLines(source);
  expect(fromLines(lines)).toBe(source);
  expect(lines.find((l) => l.text === "Inside")).toMatchObject({
    kind: "task",
    ticked: true,
    before: "  - ",
  });
  expect(lines.filter((l) => l.kind === "raw").map((l) => l.text.split("\n").length)).toEqual([3, 3]);
  expect(lines.find((l) => l.text === "Later")?.kind).toBe("heading");
});

test("adds and removes lines while editing", () => {
  const lines = toLines("# A\n- [x] One\n- [ ] Two\n");
  lines.splice(2, 0, { ...nextLine(lines[1]), text: "New" });
  lines[3].text = " ";
  expect(fromLines(lines)).toBe("# A\n- [x] One\n- [ ] New\n");
  expect(fromLines(toLines(""))).toBe("");
});

test("ticks inside a Markdown section of an answer, and not in code", () => {
  const answer =
    "Here:\n\n```markdown\n# A\n- [ ] One\n- [ ] Two\n```\n\n```\n- [ ] code\n```\n- [ ] Three\n";
  expect(labels(answer).map((l) => l.label)).toEqual(["One", "Two", "Three"]);
  expect(toggle(answer, 1)).toBe(answer.replace("[ ] Two", "[x] Two"));
  expect(toggle(answer, 2)).toBe(answer.replace("[ ] Three", "[x] Three"));
});
