<script lang="ts">
  import { app } from "#lib/app.svelte.ts";
  import NewsList from "#lib/NewsList.svelte";
  import Panel from "#lib/Panel.svelte";
  import { push } from "#lib/push.svelte.ts";
  import Switch from "#lib/Switch.svelte";

  const answered = $derived(app.news.filter((n) => !n.waiting));
  const HINTS = {
    on: "You get a notification when an answer, a result or a question comes in and you aren't looking at it. It shows how the answer begins, also on the lock screen.",
    off: "Get a notification when an answer, a result or a question comes in and you aren't looking at it, also while the app is closed.",
    blocked:
      "Notifications are blocked. Allow them for this site or app in the settings of your browser or phone.",
    unsupported:
      "This browser can't show them here. On an iPhone, add the app to the Home Screen first. Everywhere else, open it at its https address.",
  };
</script>

<Panel title="Notifications">
  <NewsList entries={app.news} />
  {#if !app.news.length}
    <p class="hint">
      You have seen everything. New answers, results of scheduled tasks and questions appear here.
    </p>
  {:else if answered.length > 1}
    <button class="ghost all" onclick={() => app.act(() => app.see(answered.map((n) => n.id)))}>
      Mark all as seen
    </button>
  {/if}
  <h2>On this device</h2>
  <Switch
    label="Show notifications"
    hint={HINTS[push.state]}
    checked={push.state === "on"}
    disabled={push.state === "blocked" || push.state === "unsupported"}
    change={(on) => app.act(() => (on ? push.switchOn() : push.switchOff()))}
  />
</Panel>

<style>
  .all {
    margin-top: 0.5rem;
    color: var(--accent);
  }
  h2 {
    margin: 1.6rem 0 0.6rem;
    font-size: 1.1rem;
  }
</style>
