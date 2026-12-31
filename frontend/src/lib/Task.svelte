<!-- A scheduled task: when it runs, what came of it, and everything that people can do with it. -->
<script lang="ts">
  import { slide } from "svelte/transition";
  import { goto } from "$app/navigation";
  import { api, type Schedule } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { at } from "./at.ts";
  import { soon, when } from "./format.ts";
  import Icon from "./Icon.svelte";
  import { quick } from "./motion.ts";
  import TaskForm from "./TaskForm.svelte";
  import { describeTiming } from "./timing.ts";

  let { task }: { task: Schedule } = $props();
  let open = $state<"edit" | "pause" | null>(null);
  let all = $state(false);
  let confirming = $state(false);
  let until = $state("");

  const path = $derived(`/api/schedules/${task.id}`);
  const results = $derived(all ? task.results : task.results.slice(0, 3));
  const elsewhere = $derived(task.time_zone !== Intl.DateTimeFormat().resolvedOptions().timeZone);
  const status = $derived.by(() => {
    if (task.paused) return task.paused_until ? `Paused until ${when(task.paused_until)}` : "Paused";
    return task.next_run_at ? `Next: ${soon(task.next_run_at)}` : "Finished";
  });

  async function change(body: unknown) {
    await api(path, { method: "PATCH", body });
    open = null;
    await app.loadSchedules();
  }

  function toggle(what: "edit" | "pause") {
    open = open === what ? null : what;
    if (open !== "pause") return;
    // A week from today. The input takes the local time, without a time zone.
    const day = new Date();
    day.setDate(day.getDate() + 7);
    const two = (n: number) => String(n).padStart(2, "0");
    until = `${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}T00:00`;
  }

  async function runNow() {
    const { conversation_id } = await api<{ conversation_id: string }>(`${path}/run`, { method: "POST" });
    await app.loadSchedules();
    await goto(at(`/scheduled/${conversation_id}`));
  }

  async function remove() {
    if (!confirming) {
      confirming = true;
      setTimeout(() => (confirming = false), 4000);
      return;
    }
    await api(path, { method: "DELETE" });
    await app.loadSchedules();
  }
</script>

<article aria-label={task.title}>
  <h2>{task.title}</h2>
  <p class="hint">{describeTiming(task.timing)}{elsewhere ? ` (${task.time_zone})` : ""}</p>
  <p class={["status", { paused: task.paused }]}>{status}</p>
  <p class="prompt">{task.prompt}</p>

  <div class="actions">
    {#if task.paused}
      <button onclick={() => app.act(() => change({ paused: false }))}>Resume</button>
    {:else if task.next_run_at}
      <button aria-expanded={open === "pause"} onclick={() => toggle("pause")}>Pause</button>
    {/if}
    <button aria-expanded={open === "edit"} onclick={() => toggle("edit")}>Edit</button>
    <button onclick={() => app.act(runNow)}>Run now</button>
    <button
      class={["ghost", { confirming, icon: !confirming }]}
      aria-label={confirming ? undefined : `Delete ${task.title}`}
      onclick={() => app.act(remove)}
    >
      {#if confirming}Delete it and its results?{:else}<Icon name="trash" />{/if}
    </button>
  </div>

  {#if open === "pause"}
    <form
      class="pause"
      transition:slide={quick()}
      onsubmit={(event) => {
        event.preventDefault();
        app.act(() => change({ paused: true, paused_until: until }));
      }}
    >
      <label>
        Pause until{elsewhere ? ` (${task.time_zone})` : ""}
        <input type="datetime-local" required bind:value={until} />
      </label>
      <button class="primary">Pause until then</button>
      <button type="button" onclick={() => app.act(() => change({ paused: true }))}>
        Pause until I resume it
      </button>
    </form>
  {:else if open === "edit"}
    <div transition:slide={quick()}>
      <TaskForm {task} save={(body) => app.act(() => change(body))} cancel={() => (open = null)} />
    </div>
  {/if}

  {#if results.length}
    <ul>
      {#each results as { id, note, waiting, running, unread, outcome, created_at } (id)}
        <li>
          <a href={at(`/scheduled/${id}`)} class={{ unread }}>
            <span class={["note", { error: outcome === "error" }]}>
              {waiting ? "Waiting for your answer" : running ? "Working on it" : note || "No answer"}
            </span>
            <span class="hint">
              {#if unread}<em>New</em>{/if}
              <time datetime={created_at}>{when(created_at)}</time>
            </span>
          </a>
        </li>
      {/each}
    </ul>
    {#if task.results.length > 3}
      <button class="ghost more" onclick={() => (all = !all)}>{all ? "Show fewer" : "Show more"}</button>
    {/if}
  {/if}
</article>

<style>
  article {
    padding: 1rem 1.1rem;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 18px;
  }
  h2,
  p {
    margin: 0;
    overflow-wrap: anywhere;
  }
  h2 {
    font-size: 1.2rem;
    line-height: 1.35;
  }
  .status {
    font-weight: 600;
    color: var(--accent);
  }
  .status.paused,
  em {
    color: var(--warm);
  }
  .prompt {
    margin-top: 0.4rem;
    white-space: pre-line;
  }
  .actions,
  .pause {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: 0.4rem;
    margin-top: 0.8rem;
  }
  .actions {
    align-items: center;
  }
  .pause label {
    display: grid;
    gap: 0.2rem;
    font-weight: 600;
  }
  .pause input {
    min-height: 2.5rem;
    padding: 0.3rem 0.7rem;
    font-weight: 400;
  }
  .confirming {
    color: var(--bad);
  }
  article ul {
    gap: 0;
    margin-top: 0.9rem;
    border-top: 1px solid var(--line);
  }
  li a {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 0 1rem;
    padding: 0.5rem 0;
    color: inherit;
    text-decoration: none;
    border-bottom: 1px solid var(--line);
  }
  li a:hover .note {
    text-decoration: underline;
  }
  .note {
    flex: 1 1 14rem;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .unread .note {
    font-weight: 600;
  }
  em {
    font-style: normal;
    font-weight: 600;
  }
  .more {
    margin: 0.3rem 0 -0.4rem -0.9rem;
  }
</style>
