import { expect, test } from "vitest";
import { addItem, isNote, labels, setTick, toggle } from "./notes.ts";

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
  expect(["a.md", "B.MD", "a.txt", "md"].map(isNote)).toEqual([true, true, false, false]);
});
