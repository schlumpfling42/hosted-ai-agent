<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { invalidate } from "$app/navigation";
  import { api, type Connector } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import { quick, shuffle } from "#lib/motion.ts";
  import Panel from "#lib/Panel.svelte";
  import Row from "#lib/Row.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
  let connectors = $derived(data.connectors);
  let label = $state("");
  let url = $state("");
  let adding = $state(false);

  const STATUS = { none: "", signed_in: "Signed in", expired: "Sign-in expired" };
  const hint = (c: Connector) => {
    const parts = [c.plugin ? "Plugin, with your own account" : c.shared ? "Shared" : c.url, STATUS[c.status]].filter(Boolean).join(", ");
    return c.allowed_tools.length ? `${parts}. Used without asking: ${c.allowed_tools.join(", ")}` : parts;
  };

  /** Shows the new list at once, and gets the real one after the server has answered. */
  function change(expected: Connector[], path: string, method: string, body?: unknown) {
    connectors = expected;
    return app.act(async () => {
      try {
        await api(`/api/connectors${path}`, { method, body });
      } finally {
        await invalidate("app:connectors");
      }
    });
  }

  const without = (gone: Connector) => connectors.filter((c) => c.id !== gone.id);
  const using = (changed: Connector, part: Partial<Connector>) =>
    connectors.map((c) => (c.id === changed.id ? { ...c, ...part } : c));

  async function add(event: SubmitEvent) {
    event.preventDefault();
    adding = true;
    await app.act(async () => {
      await api("/api/connectors", { method: "POST", body: { label, url } });
      label = url = "";
      await invalidate("app:connectors");
    });
    adding = false;
  }
</script>

<Panel title="Connectors">
  <ul>
    {#each connectors as connector (connector.id)}
      <li transition:slide={quick()} animate:flip={shuffle()}>
        <Row title={connector.label} hint={hint(connector)}>
          {#snippet before()}
            <input
              type="checkbox"
              role="switch"
              aria-label="Use {connector.label}"
              checked={connector.enabled}
              onchange={(event) => {
                const enabled = event.currentTarget.checked;
                change(using(connector, { enabled }), `/${connector.id}`, "PATCH", { enabled });
              }}
            />
          {/snippet}
          {#if connector.status === "signed_in"}
            <button
              onclick={() =>
                change(using(connector, { status: "none" }), `/${connector.id}/sign-out`, "POST")}
            >
              Sign out
            </button>
          {:else if connector.uses_oauth}
            <button class="primary" onclick={() => app.act(() => app.startSignIn(connector))}>Sign in</button>
          {/if}
          {#if connector.allowed_tools.length}
            <button
              onclick={() =>
                change(using(connector, { allowed_tools: [] }), `/${connector.id}/allowed-tools`, "DELETE")}
            >
              Ask again
            </button>
          {/if}
          {#if !connector.shared}
            <button class="ghost" onclick={() => change(without(connector), `/${connector.id}`, "DELETE")}>
              Remove
            </button>
          {/if}
        </Row>
      </li>
    {/each}
  </ul>

  <form onsubmit={add}>
    <h2>Add an MCP server</h2>
    <label>Name <input required maxlength="80" bind:value={label} /></label>
    <label>
      Address <input type="url" required placeholder="https://example.com/mcp" bind:value={url} />
    </label>
    <p class="hint">The agent asks you before it uses a tool, unless you always allow that tool.</p>
    <button class="primary" disabled={adding}>{adding ? "Adding…" : "Add server"}</button>
  </form>
</Panel>

<style>
  form {
    display: grid;
    gap: 0.9rem;
    justify-items: start;
    margin-top: 2rem;
  }
  h2,
  p {
    margin: 0;
  }
  h2 {
    font-size: 1.2rem;
  }
  label {
    display: grid;
    gap: 0.25rem;
    width: 100%;
    font-weight: 600;
  }
  label input {
    padding: 0.55rem 0.9rem;
    font-weight: 400;
  }
  [role="switch"] {
    appearance: none;
    flex: none;
    width: 2.8rem;
    height: 1.6rem;
    margin: 0;
    padding: 0.2rem;
    border-radius: 99px;
    cursor: pointer;
    background: var(--sunken);
    transition: background 0.2s;
  }
  [role="switch"]::before {
    content: "";
    display: block;
    height: 100%;
    aspect-ratio: 1;
    border-radius: 50%;
    background: var(--muted);
    transition:
      transform 0.25s cubic-bezier(0.2, 1.5, 0.4, 1),
      background 0.2s;
  }
  [role="switch"]:checked {
    background: var(--accent);
    border-color: var(--accent);
  }
  [role="switch"]:checked::before {
    transform: translateX(1.2rem);
    background: var(--on-accent);
  }
</style>
