<!--
  Shows the Markdown that models write. It draws elements from the parsed text and never inserts HTML, and it
  shows images as links, so nothing in a message can run code or call another site by itself.
-->
<script lang="ts">
  import { lexer, type Token, type Tokens } from "marked";

  let { source }: { source: string } = $props();
  const tokens = $derived(lexer(source, { gfm: true, breaks: true }));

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
    {:else if token.type === "checkbox"}<input type="checkbox" checked={token.checked} disabled />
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
    {#if token.type === "paragraph"}
      <p>{@render inline(token.tokens ?? [])}</p>
    {:else if token.type === "heading"}
      <svelte:element this={`h${Math.min(token.depth + 1, 4)}`}>
        {@render inline(token.tokens ?? [])}
      </svelte:element>
    {:else if token.type === "code"}
      <pre><code>{token.text}</code></pre>
    {:else if token.type === "blockquote"}
      <blockquote>{@render blocks(token.tokens ?? [])}</blockquote>
    {:else if token.type === "list"}
      {const list = $derived(token as Tokens.List)}
      <svelte:element this={list.ordered ? "ol" : "ul"} start={list.start || undefined}>
        {#each list.items as item, j (j)}
          <li>{@render blocks(item.tokens)}</li>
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

<div class="markdown">{@render blocks(tokens)}</div>

<style>
  .markdown {
    overflow-wrap: anywhere;
  }
  .markdown > :global(:first-child) {
    margin-top: 0;
  }
  :is(h2, h3, h4) {
    font-size: 1.1rem;
    margin: 1.2rem 0 0.4rem;
  }
  :is(ul, ol) {
    padding-left: 1.5rem;
  }
  li > :global(p) {
    margin: 0.3rem 0;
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
  }
  :is(th, td) {
    border: 1px solid var(--line);
    padding: 0.3rem 0.6rem;
    text-align: left;
  }
</style>
