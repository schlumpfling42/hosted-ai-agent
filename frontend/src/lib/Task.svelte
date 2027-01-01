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
  let clearing = $state(false);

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

  const finished = $derived(task.results.filter((r) => !r.running));

  async function removeResult(id: string) {
    await api(`/api/conversations/${id}`, { method: "DELETE" });
    await Promise.all([app.loadSchedules(), app.loadNews()]);
  }

  async function clear() {
    if (!clearing) {
      clearing = true;
      setTimeout(() => (clearing = false), 4000);
      return;
    }
    clearing = false;
    const newest = encodeURIComponent(finished[0].created_at);
    await api(`${path}/results?until=${newest}`, { method: "DELETE" });
    await Promise.all([app.loadSchedules(), app.loadNews()]);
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
        <li transition:slide={quick()}>
          <a href={at(`/scheduled/${id}`)} class={{ unread }}>
            <span class={["note", { error: outcome === "error" }]}>
              {waiting ? "Waiting for your answer" : running ? "Working on it" : note || "No answer"}
            </span>
            <span class="hint">
              {#if unread}<em>New</em>{/if}
              <time datetime={created_at}>{when(created_at)}</time>
            </span>
          </a>
          {#if !running}
            <button
              class="ghost icon"
              aria-label="Delete the result from {when(created_at)}"
              title="Delete"
              onclick={() => app.act(() => removeResult(id))}
            >
              <Icon name="trash" size={18} />
            </button>
          {/if}
        </li>
      {/each}
    </ul>
    <div class="more">
      {#if task.results.length > 3}
        <button class="ghost" onclick={() => (all = !all)}>{all ? "Show fewer" : "Show more"}</button>
      {/if}
      {#if finished.length > 1}
        <button class={["ghost", "clear", { confirming: clearing }]} onclick={() => app.act(clear)}>
          {clearing ? "Delete all? Files stay" : "Delete all results"}
        </button>
      {/if}
    </div>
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
  li {
    display: flex;
    align-items: center;
    gap: 0.3rem;
    border-bottom: 1px solid var(--line);
  }
  li button {
    flex: none;
    margin-right: -0.5rem;
    color: var(--muted);
  }
  li a {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 0 1rem;
    padding: 0.5rem 0;
    color: inherit;
    text-decoration: none;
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
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    margin: 0.3rem -0.9rem -0.4rem;
  }
  .clear {
    margin-left: auto;
  }
  .clear:not(.confirming) {
    color: var(--muted);
  }
</style>
