import { expect, test } from "vitest";
import { readShare } from "./share.ts";

function share(fields: Record<string, string>, ...files: File[]) {
  const form = new FormData();
  for (const [name, value] of Object.entries(fields)) form.append(name, value);
  for (const file of files) form.append("files", file);
  return readShare(form);
}

test("takes files with their caption, but not their title", () => {
  const photo = new File(["x"], "photo.jpg", { type: "image/jpeg" });
  const { files, text } = share({ title: "photo.jpg", text: "At the lake" }, photo);
  expect(files.map((f) => f.name)).toEqual(["photo.jpg"]);
  expect(text).toBe("At the lake");
});

test("takes links, without saying anything twice", () => {
  const url = "https://example.com/a";
  expect(share({ title: "A page", text: url }).text).toBe(`A page\n${url}`);
  expect(share({ title: "A page", text: `A page ${url}`, url }).text).toBe(`A page ${url}`);
  expect(share({ text: url, url }).text).toBe(url);
});

test("ignores empty file fields", () => {
  expect(share({}, new File([], ""))).toEqual({ files: [], text: "" });
});
