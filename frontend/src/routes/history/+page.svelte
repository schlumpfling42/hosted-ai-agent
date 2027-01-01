<script lang="ts">
  import type { PastEntry } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import Panel from "#lib/Panel.svelte";
  import PastList from "#lib/PastList.svelte";

  const KINDS: { kind: PastEntry["kind"] | ""; label: string }[] = [
    { kind: "", label: "All" },
    { kind: "chat", label: "Chats" },
    { kind: "quick", label: "Quick" },
    { kind: "scheduled", label: "Scheduled" },
    { kind: "file", label: "Files" },
  ];
  const filter = $derived(app.pastFilter);
  let timer: ReturnType<typeof setTimeout> | undefined;

  /** Waits until someone stops typing for a moment. */
  function find(search: string) {
    clearTimeout(timer);
    timer = setTimeout(() => app.act(() => app.filterPast({ search })), 250);
  }

  $effect(() => () => {
    clearTimeout(timer);
    app.past = null;
  });
</script>

<Panel title="History">
  <input
    type="search"
    placeholder="Find in the history"
    aria-label="Find in the history"
    maxlength="200"
    value={filter.search}
    oninput={(event) => find(event.currentTarget.value)}
  />
  <div class="kinds" role="group" aria-label="What to show">
    {#each KINDS as { kind, label } (kind)}
      <button
        class="ghost"
        aria-pressed={filter.kind === kind}
        onclick={() => app.act(() => app.filterPast({ kind }))}
      >
        {label}
      </button>
    {/each}
  </div>
  {#if app.past}
    <PastList entries={app.past.entries} />
    {#if app.past.more}
      <button class="more" onclick={() => app.act(() => app.filterPast("more"))}>Show more</button>
    {:else if !app.past.entries.length}
      <p class="hint">
        {filter.search.trim() || filter.kind
          ? "Nothing like that is in the history."
          : "Everything that you do here appears in this list."}
      </p>
    {/if}
  {/if}
</Panel>

<style>
  input {
    width: 100%;
    padding: 0.5rem 0.9rem;
  }
  .kinds {
    display: flex;
    gap: 0.2rem;
    width: fit-content;
    max-width: 100%;
    margin: 0.7rem 0 0.9rem;
    padding: 0.2rem;
    overflow-x: auto;
    border-radius: 99px;
    background: color-mix(in srgb, var(--ink) 6%, transparent);
  }
  .kinds button {
    flex: none;
    padding: 0 0.8rem;
    border-radius: 99px;
  }
  .kinds [aria-pressed="true"] {
    font-weight: 600;
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 17%, transparent);
  }
  .more {
    display: block;
    margin: 0.9rem auto 0;
  }
  @media (max-width: 420px) {
    .kinds {
      gap: 0;
    }
    .kinds button {
      padding: 0 0.65rem;
    }
  }
</style>
