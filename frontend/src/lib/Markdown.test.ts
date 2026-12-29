import { render } from "svelte/server";
import { expect, test } from "vitest";
import Markdown from "./Markdown.svelte";

const html = (source: string) =>
  render(Markdown, { props: { source } })
    .body.replace(/<!--.*?-->/g, "")
    .replace(/ class="[^"]*"/g, "");

test("draws what models usually write", () => {
  const result = html(
    "# Plan\n\nGo **now**, `x < 1`.\n\n1. One\n   - Two\n\n| A |\n|---|\n| b |\n\n```\n<b>\n```",
  );
  expect(result).toContain("<h2>Plan</h2>");
  expect(result).toMatch(/Go\s?<strong>now<\/strong>, <code>x &lt; 1<\/code>\./);
  expect(result).toMatch(/<ol[^>]*>\s*<li>One\s*<ul>\s*<li>Two<\/li>/);
  expect(result).toContain("<td>b</td>");
  expect(result).toContain("<pre><code>&lt;b></code></pre>");
});

test("keeps words and formatting apart exactly as written", () => {
  expect(html("a**b**c *d* e")).toContain("a<strong>b</strong>c <em>d</em> e");
});

test("never turns message text into live HTML", () => {
  expect(html("<img src=x onerror=alert(1)>")).not.toContain("<img");
  expect(html("hi <script>alert(1)</script>")).not.toContain("<script");
});

test("shows images as links and drops unsafe addresses", () => {
  const image = html("![chart](https://example.com/a.png)");
  expect(image).not.toContain("<img");
  expect(image).toContain('href="https://example.com/a.png"');
  expect(html("[click](javascript:alert(1))")).not.toContain("<a");
});

test("decodes entities once", () => {
  expect(html("Q&amp;A &amp;lt;")).toContain("Q&amp;A &amp;lt;");
});
