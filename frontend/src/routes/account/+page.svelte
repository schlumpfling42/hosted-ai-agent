<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { invalidate } from "$app/navigation";
  import { api, type LoginSession } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import { at } from "#lib/at.ts";
  import { browserName, when } from "#lib/format.ts";
  import { quick, shuffle } from "#lib/motion.ts";
  import { phoneListens } from "#lib/phone-speech.ts";
  import Panel from "#lib/Panel.svelte";
  import { push } from "#lib/push.svelte.ts";
  import Row from "#lib/Row.svelte";
  import Switch from "#lib/Switch.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();

  async function signOut(session: LoginSession) {
    if (session.current) {
      push.forget();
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
  {#if app.config?.voice}
    <h2>Voice</h2>
    <Switch
      label="Check speech before sending"
      hint="Your words appear in the message box while you speak. You can correct them, and then send them yourself. This applies to this browser."
      checked={app.liveText}
      change={(on) => app.setLiveText(on)}
    />
    {#if phoneListens}
      <div class="next">
        <Switch
          label="Use this phone's speech recognition"
          hint="The phone may send what you say to Google. If it can't understand speech, your own server does it. This applies to this browser."
          checked={app.phoneSpeech}
          change={(on) => app.setPhoneSpeech(on)}
        />
      </div>
    {/if}
    <h2>Sign-ins</h2>
  {/if}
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

<style>
  h2 {
    margin: 1.6rem 0 0.6rem;
    font-size: 1.1rem;
  }
  .next {
    margin-top: 0.6rem;
  }
</style>
