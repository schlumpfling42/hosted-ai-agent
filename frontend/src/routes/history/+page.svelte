<script lang="ts">
  import { app } from "#lib/app.svelte.ts";
  import Panel from "#lib/Panel.svelte";
  import QuickList from "#lib/QuickList.svelte";

  let filter = $state("");
  const shown = $derived.by(() => {
    const wanted = filter.trim().toLowerCase();
    return app.history.filter((e) => `${e.title}\n${e.note}`.toLowerCase().includes(wanted));
  });
</script>

<Panel title="History">
  {#if app.history.length > 5}
    <input
      type="search"
      placeholder="Find a quick prompt"
      aria-label="Find a quick prompt"
      bind:value={filter}
    />
  {/if}
  <QuickList entries={shown} />
  {#if !shown.length}
    <p class="hint">
      {filter ? "No quick prompt has that in it." : "Quick prompts appear here when they are done."}
    </p>
  {/if}
</Panel>

<style>
  input {
    width: 100%;
    margin-bottom: 0.8rem;
    padding: 0.5rem 0.9rem;
  }
</style>
