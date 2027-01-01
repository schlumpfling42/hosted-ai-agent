<!-- What the person hasn't seen yet, and what the agent waits for. -->
<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import type { News } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { at } from "./at.ts";
  import { when } from "./format.ts";
  import Icon, { type IconName } from "./Icon.svelte";
  import { quick, shuffle } from "./motion.ts";

  let { entries }: { entries: News[] } = $props();
  const ICONS: Record<News["kind"], IconName> = { chat: "chat", quick: "bolt", scheduled: "clock" };
</script>

<ul>
  {#each entries as { id, kind, path, title, note, waiting, failed, updated_at } (id)}
    <li class={{ waiting }} transition:slide={quick()} animate:flip={shuffle()}>
      <a href={at(path)}>
        <span class="mark"><Icon name={ICONS[kind]} size={18} /></span>
        <span class="what">
          <strong>{title}</strong>
          <span class={["note", { error: failed }]}>
            {waiting ? "Waiting for your answer" : note || "Finished"}
          </span>
          <time class="hint" datetime={updated_at}>{when(updated_at)}</time>
        </span>
      </a>
      {#if !waiting}
        <button
          class="ghost icon"
          aria-label="Mark as seen: {title}"
          title="Mark as seen"
          onclick={() => app.act(() => app.see([id]))}
        >
          <Icon name="check" />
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
    align-items: center;
    min-width: 0;
    padding-right: 0.4rem;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
  }
  li:hover {
    border-color: var(--accent);
  }
  li.waiting {
    border-color: var(--warm);
  }
  a {
    flex: 1;
    min-width: 0;
    display: flex;
    gap: 0.7rem;
    padding: 0.7rem 0.4rem 0.7rem 0.9rem;
    line-height: 1.4;
    color: inherit;
    text-decoration: none;
    border-radius: 16px;
  }
  .mark {
    margin-top: 0.15rem;
    color: var(--accent);
  }
  .waiting .mark,
  .waiting .note {
    color: var(--warm);
  }
  .waiting .note {
    font-weight: 600;
  }
  .what {
    flex: 1;
    min-width: 0;
    display: grid;
  }
  strong {
    overflow: hidden;
    font-weight: 600;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .note {
    display: -webkit-box;
    overflow: hidden;
    overflow-wrap: anywhere;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
  }
  time {
    font-size: 0.82rem;
  }
</style>
