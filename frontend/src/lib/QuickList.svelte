<!-- Quick prompts from before: what was asked, and what came of it. -->
<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { api, type QuickEntry } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { at } from "./at.ts";
  import { when } from "./format.ts";
  import Icon from "./Icon.svelte";
  import { quick, shuffle } from "./motion.ts";
  import { continueAsChat } from "./quick.ts";

  let { entries }: { entries: QuickEntry[] } = $props();

  async function remove(id: string) {
    app.history = app.history.filter((e) => e.id !== id);
    try {
      await api(`/api/conversations/${id}`, { method: "DELETE" });
    } finally {
      await app.loadHistory();
    }
  }
</script>

<ul>
  {#each entries as { id, title, note, outcome, waiting, created_at } (id)}
    <li transition:slide={quick()} animate:flip={shuffle()}>
      <span class={["mark", outcome]}>
        <Icon name={outcome === "done" ? "check" : outcome === "running" ? "bolt" : "close"} size={16} />
      </span>
      <div class="what">
        <strong><a href={at(outcome === "running" ? "/quick" : `/history/${id}`)}>{title}</a></strong>
        {#if outcome === "running"}
          <a href={at("/quick")}>{waiting ? "Waiting for your answer" : "Working on it"}</a>
        {:else}
          <p>{note}</p>
        {/if}
        <time class="hint" datetime={created_at}>{when(created_at)}</time>
      </div>
      {#if outcome !== "running"}
        <button
          class="ghost icon"
          aria-label="Continue as a chat: {title}"
          title="Continue as a chat"
          onclick={() => app.act(() => continueAsChat(id))}
        >
          <Icon name="chat" />
        </button>
        <button
          class="ghost icon"
          aria-label="Delete {title}"
          title="Delete"
          onclick={() => app.act(() => remove(id))}
        >
          <Icon name="trash" />
        </button>
      {/if}
    </li>
  {/each}
</ul>

<style>
  ul {
    display: grid;
    gap: 0.6rem;
    margin: 0;
    padding: 0;
    list-style: none;
    text-align: left;
  }
  li {
    display: flex;
    align-items: flex-start;
    gap: 0.2rem;
    padding: 0.7rem 0.5rem 0.7rem 0.9rem;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
  }
  .mark {
    display: grid;
    margin: 0.3rem 0.5rem 0 0;
    color: var(--muted);
  }
  .mark.done {
    color: var(--accent);
  }
  .mark.running {
    color: var(--warm);
  }
  .mark.error {
    color: var(--bad);
  }
  .what {
    flex: 1;
    min-width: 0;
    line-height: 1.45;
    overflow-wrap: anywhere;
  }
  strong {
    display: block;
    font-weight: 600;
  }
  strong a:not(:hover) {
    color: inherit;
    text-decoration: none;
  }
  p {
    margin: 0;
    white-space: pre-line;
  }
  time {
    font-size: 0.82rem;
  }
</style>
