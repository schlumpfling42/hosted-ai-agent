<!--
  Shows the Markdown that models write. It draws elements from the parsed text and never inserts HTML, and it
  shows images as links, so nothing in a message can run code or call another site by itself.
-->
<script lang="ts">
  import type { Token, Tokens } from "marked";
  import CopyButton from "./CopyButton.svelte";
  import { boxes, isSection, parse } from "./notes.ts";

  // While the text is still being written, new parts fade in and a cursor marks the end.
  type Props = {
    source: string;
    writing?: boolean;
    /** Lets people tick the boxes. Gets the number of the box, counted from 0. */
    tick?: (index: number, ticked: boolean) => void;
  };
  let { source, writing = false, tick }: Props = $props();
  const tokens = $derived(parse(source));
  const order = $derived(new Map(tick ? boxes(tokens).map((box, i) => [box as Token, i]) : []));

  const ENTITIES: Record<string, string> = {
    amp: "&",
    lt: "<",
    gt: ">",
    quot: '"',
    apos: "'",
    nbsp: "\u00a0",
  };

  function plain(text: string) {
    return text.replace(/&(?:#(\d{1,6})|#x([0-9a-f]{1,5})|(\w+));/gi, (match, decimal, hex, name) => {
      if (name) return ENTITIES[name] ?? match;
      return String.fromCodePoint(decimal ? Number(decimal) : parseInt(hex, 16));
    });
  }

  const safe = (href: string) => /^(https?:|mailto:)/i.test(href);
</script>

{#snippet inline(tokens: Token[])}
  {#each tokens as token, i (i)}
    {#if token.type === "strong"}<strong>{@render inline(token.tokens ?? [])}</strong>
    {:else if token.type === "em"}<em>{@render inline(token.tokens ?? [])}</em>
    {:else if token.type === "del"}<del>{@render inline(token.tokens ?? [])}</del>
    {:else if token.type === "codespan"}<code>{token.text}</code>
    {:else if token.type === "br"}<br />
    {:else if token.type === "checkbox"}<input
        type="checkbox"
        checked={token.checked}
        disabled={!tick}
        onchange={(event) => tick?.(order.get(token)!, event.currentTarget.checked)}
      />
    {:else if (token.type === "link" || token.type === "image") && safe(token.href)}<a
        href={token.href}
        target="_blank"
        rel="noopener noreferrer"
      >
        {#if token.type === "link"}{@render inline(token.tokens ?? [])}{:else}{plain(
            token.text || token.href,
          )}{/if}
      </a>
    {:else if token.type === "escape"}{token.text}
    {:else if token.type === "text"}{#if token.tokens}{@render inline(token.tokens)}{:else}{plain(
          token.text,
        )}{/if}
    {:else}{token.raw}{/if}
  {/each}
{/snippet}

{#snippet blocks(tokens: Token[])}
  {#each tokens as token, i (i)}
    {#if token.type === "paragraph" && tick && token.tokens?.[0]?.type === "checkbox"}
      <label>{@render inline(token.tokens)}</label>
    {:else if token.type === "paragraph"}
      <p>{@render inline(token.tokens ?? [])}</p>
    {:else if token.type === "heading"}
      <svelte:element this={`h${Math.min(token.depth + 1, 4)}`}>
        {@render inline(token.tokens ?? [])}
      </svelte:element>
    {:else if isSection(token)}
      <section>{@render blocks(token.tokens ?? [])}</section>
    {:else if token.type === "code"}
      <figure>
        <figcaption>
          <span>{token.lang || "text"}</span>
          <CopyButton text={token.text} label="Copy code" />
        </figcaption>
        <pre><code>{token.text}</code></pre>
      </figure>
    {:else if token.type === "blockquote"}
      <blockquote>{@render blocks(token.tokens ?? [])}</blockquote>
    {:else if token.type === "list"}
      {const list = $derived(token as Tokens.List)}
      <svelte:element this={list.ordered ? "ol" : "ul"} start={list.start || undefined}>
        {#each list.items as item, j (j)}
          {#if tick && item.tokens[0]?.type === "checkbox"}
            <li>
              <label>{@render inline(item.tokens.slice(0, 2))}</label>
              {@render blocks(item.tokens.slice(2))}
            </li>
          {:else}
            <li>{@render blocks(item.tokens)}</li>
          {/if}
        {/each}
      </svelte:element>
    {:else if token.type === "table"}
      {const table = $derived(token as Tokens.Table)}
      <div class="table">
        <table>
          <thead>
            <tr>
              {#each table.header as cell, j (j)}<th>{@render inline(cell.tokens)}</th>{/each}
            </tr>
          </thead>
          <tbody>
            {#each table.rows as row, j (j)}
              <tr>
                {#each row as cell, k (k)}<td>{@render inline(cell.tokens)}</td>{/each}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else if token.type === "hr"}
      <hr />
    {:else if token.type !== "space" && token.type !== "def"}
      {@render inline([token])}
    {/if}
  {/each}
{/snippet}

<div class={["markdown", { writing }]}>{@render blocks(tokens)}</div>

<style>
  .markdown {
    overflow-wrap: anywhere;
  }
  .markdown > :global(:first-child) {
    margin-top: 0;
  }
  .markdown > :global(:last-child) {
    margin-bottom: 0;
  }
  .writing > :global(*) {
    animation: appear 0.4s ease-out;
  }
  .writing > :global(:is(p, h2, h3, h4):last-child)::after {
    content: "";
    display: inline-block;
    width: 0.5em;
    height: 1.05em;
    margin-left: 0.15em;
    vertical-align: -0.15em;
    border-radius: 2px;
    background: var(--accent);
    animation: cursor 1s ease-in-out infinite;
  }
  section {
    margin: 0.9rem 0;
    padding: 0.9rem 1.1rem;
    border: 1px solid var(--line);
    border-radius: 14px;
    background: var(--surface);
  }
  section > :global(:first-child) {
    margin-top: 0;
  }
  section > :global(:last-child) {
    margin-bottom: 0;
  }
  figure {
    margin: 0.9rem 0;
    overflow: hidden;
    border: 1px solid var(--line);
    border-radius: 12px;
    background: var(--sunken);
  }
  figcaption {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0.2rem 0.4rem 0.2rem 0.9rem;
    border-bottom: 1px solid var(--line);
    color: var(--muted);
    font-size: 0.8rem;
  }
  figure pre {
    margin: 0;
    border: 0;
    border-radius: 0;
    background: none;
  }
  :is(p, li, td) > code {
    padding: 0.1em 0.35em;
    border-radius: 5px;
    background: var(--sunken);
  }
  hr {
    border: 0;
    border-top: 1px solid var(--line);
  }
  @keyframes appear {
    from {
      opacity: 0;
      transform: translateY(6px);
    }
  }
  @keyframes cursor {
    50% {
      opacity: 0.15;
    }
  }
  :is(h2, h3, h4) {
    font-family: var(--display);
    font-size: 1.15rem;
    line-height: 1.3;
    margin: 1.2rem 0 0.4rem;
  }
  /* Also inside a page that has its own look for lists. */
  .markdown :is(ul, ol) {
    display: block;
    margin: 0.6rem 0;
    padding-left: 1.5rem;
  }
  .markdown ul {
    list-style: disc;
  }
  li > :global(p) {
    margin: 0.3rem 0;
  }
  /* Something to tick off. The whole line can be pressed. */
  li:has(> :global(:is(label, input, p > input))) {
    list-style: none;
  }
  label {
    display: block;
    margin-left: -1.5rem;
    padding: 0.45rem 0.3rem 0.45rem 2.3rem;
    line-height: 1.45;
    border-radius: 10px;
    cursor: pointer;
  }
  label:hover {
    background: color-mix(in srgb, var(--ink) 5%, transparent);
  }
  label input {
    float: left;
    width: 1.35rem;
    height: 1.35rem;
    margin: 0.05rem 0 0 -2rem;
    accent-color: var(--accent);
    cursor: pointer;
  }
  label:has(input:checked) {
    color: var(--muted);
    text-decoration: line-through;
  }
  blockquote {
    margin: 1rem 0;
    padding-left: 1rem;
    border-left: 3px solid var(--line);
    color: var(--muted);
  }
  .table {
    overflow-x: auto;
  }
  table {
    border-collapse: collapse;
    font-variant-numeric: tabular-nums;
  }
  :is(th, td) {
    border-bottom: 1px solid var(--line);
    padding: 0.45rem 0.9rem 0.45rem 0;
    text-align: left;
  }
</style>
