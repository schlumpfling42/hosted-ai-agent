<script lang="ts">
  import { invalidate } from "$app/navigation";
  import { api, type LoginSession } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import { when } from "#lib/format.ts";
  import Panel from "#lib/Panel.svelte";
  import Row from "#lib/Row.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();

  async function signOut(session: LoginSession) {
    if (session.current) {
      await api("/auth/logout", { method: "POST" });
      location.assign("/"); // Loads the app again, so that nothing of this person stays in memory.
      return;
    }
    await api(`/api/login-sessions/${session.id}`, { method: "DELETE" });
    await invalidate("app:account");
  }
</script>

<Panel title="Account">
  <p>Signed in as {data.email}</p>
  <ul>
    {#each data.sessions as session (session.id)}
      <Row
        title={session.user_agent || "Unknown browser"}
        hint={session.current ? "This browser" : `Last used ${when(session.last_seen_at)}`}
      >
        <button onclick={() => app.act(() => signOut(session))}>Sign out</button>
      </Row>
    {/each}
  </ul>
</Panel>
