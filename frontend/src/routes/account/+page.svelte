<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { invalidate } from "$app/navigation";
  import { api, type LoginSession } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import { at } from "#lib/at.ts";
  import { browserName, when } from "#lib/format.ts";
  import { quick, shuffle } from "#lib/motion.ts";
  import Panel from "#lib/Panel.svelte";
  import Row from "#lib/Row.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();

  async function signOut(session: LoginSession) {
    if (session.current) {
      await api("/auth/logout", { method: "POST" });
      location.assign(at("/")); // Loads the app again, so that nothing of this person stays in memory.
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
      <li transition:slide={quick()} animate:flip={shuffle()}>
        <Row
          title={browserName(session.user_agent)}
          hint={session.current ? "This browser" : `Last used ${when(session.last_seen_at)}`}
        >
          <button onclick={() => app.act(() => signOut(session))}>Sign out</button>
        </Row>
      </li>
    {/each}
  </ul>
</Panel>
