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
  {#if app.config?.voice}
    <h2>Voice</h2>
    <label>
      <input
        type="checkbox"
        role="switch"
        checked={app.liveText}
        onchange={(event) => app.setLiveText(event.currentTarget.checked)}
      />
      <span>
        <strong>Check speech before sending</strong>
        <span class="hint">
          Your words appear in the message box while you speak. You can correct them, and then send them
          yourself. This applies to this browser.
        </span>
      </span>
    </label>
    {#if phoneListens}
      <label>
        <input
          type="checkbox"
          role="switch"
          checked={app.phoneSpeech}
          onchange={(event) => app.setPhoneSpeech(event.currentTarget.checked)}
        />
        <span>
          <strong>Use this phone's speech recognition</strong>
          <span class="hint">
            The phone may send what you say to Google. If it can't understand speech, your own server does it.
            This applies to this browser.
          </span>
        </span>
      </label>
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
  label {
    display: flex;
    align-items: start;
    gap: 0.8rem;
    padding: 0.8rem 1rem;
    line-height: 1.4;
    cursor: pointer;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
  }
  label + label {
    margin-top: 0.6rem;
  }
  input {
    flex: none;
    width: 1.2rem;
    height: 1.2rem;
    margin: 0.1rem 0 0;
    accent-color: var(--accent);
  }
  strong {
    display: block;
    font-weight: 600;
  }
</style>
