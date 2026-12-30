<!-- The agent's question whether it may use a tool. -->
<script lang="ts">
  import type { Approval, Decision, ToolCall } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { inputLines } from "./format.ts";

  type Props = { call: ToolCall; approval: Approval; answer: (decision: Decision) => Promise<void> };
  let { call, approval, answer }: Props = $props();
  let sending = $state(false);

  async function choose(decision: Decision) {
    sending = true;
    await app.act(() => answer(decision));
    sending = false;
  }
</script>

<section aria-label="The agent asks for permission">
  <h3>
    {#if approval.connector}
      Use <b>{approval.tool}</b> from <b>{approval.connector}</b>?
    {:else if call.name === "read_web_page"}
      Open this web page?
    {:else}
      Use <b>{call.name.replaceAll("_", " ")}</b>?
    {/if}
  </h3>
  {#if approval.note}<p class="hint">{approval.note}</p>{/if}
  <dl>
    {#each inputLines(call.input) as { name, value } (name)}
      <dt>{name}</dt>
      <dd>{value}</dd>
    {/each}
  </dl>
  <div class="actions">
    <button class="primary" disabled={sending} onclick={() => choose("once")}>Allow once</button>
    {#if approval.connector}
      <button disabled={sending} onclick={() => choose("always")}>Always allow</button>
    {/if}
    <button class="ghost" disabled={sending} onclick={() => choose("deny")}>Don't allow</button>
  </div>
</section>

<style>
  section {
    display: grid;
    gap: 0.7rem;
    padding: 1rem 1.1rem;
    background: var(--surface);
    border: 1px solid var(--warm);
    border-radius: 18px;
    box-shadow: var(--shadow);
  }
  h3,
  p,
  dl,
  dd {
    margin: 0;
  }
  h3 {
    font: 500 1.05rem var(--body);
    overflow-wrap: anywhere;
  }
  dl {
    display: grid;
    grid-template-columns: fit-content(9rem) minmax(0, 1fr);
    gap: 0.35rem 0.9rem;
    max-height: 16rem;
    overflow-y: auto;
    padding: 0.7rem 0.9rem;
    font-size: 0.92rem;
    border-radius: 11px;
    background: var(--sunken);
  }
  dl:not(:has(dt)) {
    display: none;
  }
  dt {
    color: var(--muted);
    overflow-wrap: anywhere;
  }
  dd {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }
</style>
