<script lang="ts">
  import { invalidate } from "$app/navigation";
  import { api, type Connector } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import Panel from "#lib/Panel.svelte";
  import Row from "#lib/Row.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
  let label = $state("");
  let url = $state("");

  const STATUS = { none: "", signed_in: "Signed in", expired: "Sign-in expired" };
  const hint = (c: Connector) => [c.shared ? "Shared" : c.url, STATUS[c.status]].filter(Boolean).join(", ");

  function change(path: string, method: string, body?: unknown) {
    return app.act(async () => {
      try {
        await api(`/api/connectors${path}`, { method, body });
      } finally {
        await invalidate("app:connectors");
      }
    });
  }

  function add(event: SubmitEvent) {
    event.preventDefault();
    return app.act(async () => {
      await api("/api/connectors", { method: "POST", body: { label, url } });
      label = url = "";
      await invalidate("app:connectors");
    });
  }
</script>

<Panel title="Connectors">
  <ul>
    {#each data.connectors as connector (connector.id)}
      <Row title={connector.label} hint={hint(connector)}>
        {#snippet before()}
          <input
            type="checkbox"
            aria-label="Use {connector.label}"
            checked={connector.enabled}
            onchange={(event) =>
              change(`/${connector.id}`, "PATCH", { enabled: event.currentTarget.checked })}
          />
        {/snippet}
        {#if connector.status === "signed_in"}
          <button onclick={() => change(`/${connector.id}/sign-out`, "POST")}>Sign out</button>
        {:else if connector.uses_oauth}
          <button onclick={() => app.act(() => app.startSignIn(connector))}>Sign in</button>
        {/if}
        {#if !connector.shared}
          <button onclick={() => change(`/${connector.id}`, "DELETE")}>Remove</button>
        {/if}
      </Row>
    {/each}
  </ul>

  <form onsubmit={add}>
    <h2>Add an MCP server</h2>
    <label>Name <input required maxlength="80" bind:value={label} /></label>
    <label>
      Address <input type="url" required placeholder="https://example.com/mcp" bind:value={url} />
    </label>
    <p class="hint">The agent can use its tools without asking first, so add only servers that you trust.</p>
    <button class="primary">Add</button>
  </form>
</Panel>

<style>
  form {
    display: grid;
    gap: 0.7rem;
    justify-items: start;
    margin-top: 1.5rem;
  }
  h2,
  p {
    margin: 0;
    font-size: 1rem;
  }
  label {
    display: grid;
    width: 100%;
  }
  label input {
    padding: 0.5rem 0.7rem;
  }
  input[type="checkbox"] {
    width: 1.1rem;
    height: 1.1rem;
    accent-color: var(--accent);
  }
</style>
