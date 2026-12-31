<!-- Changes a scheduled task. -->
<script lang="ts">
  import { untrack } from "svelte";
  import { DAYS, type Schedule } from "./api.ts";
  import Icon from "./Icon.svelte";
  import { dayName, only, repeatOf, type Repeat } from "./timing.ts";

  type Props = { task: Schedule; save: (body: unknown) => Promise<void>; cancel: () => void };
  let { task, save, cancel }: Props = $props();

  // A copy, so that a refresh of the list doesn't take away what someone is typing.
  const start = untrack(() => $state.snapshot(task) as Schedule);
  let title = $state(start.title);
  let prompt = $state(start.prompt);
  let zone = $state(start.time_zone);
  let timing = $state(start.timing);
  let repeat = $state<Repeat>(repeatOf(start.timing));
  let saving = $state(false);

  const zones = [...new Set([start.time_zone, ...Intl.supportedValuesOf("timeZone")])].sort();
  const REPEATS: [Repeat, string][] = [
    ["daily", "Every day"],
    ["weekly", "On some days of the week"],
    ["monthly", "Once a month"],
    ["once", "Only once"],
  ];

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    const changed = only($state.snapshot(timing), repeat);
    const same = JSON.stringify(changed) === JSON.stringify(start.timing) && zone === start.time_zone;
    saving = true;
    // Without a new time, a task that is over can still get another name.
    await save({
      title: title.trim(),
      prompt: prompt.trim(),
      ...(same ? {} : { timing: changed, time_zone: zone }),
    });
    saving = false;
  }
</script>

<form onsubmit={submit}>
  <label>Name <input required maxlength="200" pattern=".*\S.*" bind:value={title} /></label>
  <label>What to do <textarea required rows="4" maxlength="20000" bind:value={prompt}></textarea></label>
  <label>
    Repeats
    <select bind:value={repeat}>
      {#each REPEATS as [value, text] (value)}<option {value}>{text}</option>{/each}
    </select>
  </label>
  {#if repeat === "weekly"}
    <fieldset>
      <legend>Days</legend>
      {#each DAYS as day (day)}
        <label class="day">
          <input type="checkbox" value={day} bind:group={timing.days} />
          {dayName(day, "short")}
        </label>
      {/each}
    </fieldset>
  {:else if repeat === "monthly"}
    <label>
      Day of the month
      <input type="number" min="1" max="31" required bind:value={timing.day_of_month} />
      <span class="hint">In shorter months, 31 means the last day.</span>
    </label>
  {:else if repeat === "once"}
    <label>Date <input type="date" required bind:value={timing.date} /></label>
  {/if}
  <fieldset>
    <legend>{timing.times.length > 1 ? "Times" : "Time"}</legend>
    {#each timing.times, i (i)}
      <span class="time">
        <input type="time" required aria-label="Time {i + 1}" bind:value={timing.times[i]} />
        {#if timing.times.length > 1}
          <button
            type="button"
            class="ghost icon"
            aria-label="Remove time {i + 1}"
            onclick={() => timing.times.splice(i, 1)}
          >
            <Icon name="close" size={16} />
          </button>
        {/if}
      </span>
    {/each}
    {#if timing.times.length < 24}
      <button type="button" class="ghost" onclick={() => timing.times.push("12:00")}>Add a time</button>
    {/if}
  </fieldset>
  <label>
    Time zone
    <select bind:value={zone}>
      {#each zones as name (name)}<option>{name}</option>{/each}
    </select>
  </label>
  <div class="buttons">
    <button class="primary" disabled={saving || (repeat === "weekly" && !timing.days.length)}>Save</button>
    <button type="button" onclick={cancel}>Cancel</button>
  </div>
</form>

<style>
  form {
    display: grid;
    gap: 0.9rem;
    padding-top: 1rem;
  }
  label {
    display: grid;
    gap: 0.25rem;
    font-weight: 600;
  }
  input,
  textarea,
  select {
    min-width: 0;
    max-width: 100%;
    min-height: 2.5rem;
    padding: 0.45rem 0.8rem;
    font-weight: 400;
  }
  textarea {
    resize: vertical;
  }
  fieldset {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem 0.9rem;
    margin: 0;
    padding: 0;
    border: 0;
  }
  legend {
    margin-bottom: 0.25rem;
    font-weight: 600;
  }
  .day {
    display: flex;
    align-items: center;
    gap: 0.35rem;
    font-weight: 400;
  }
  .day input {
    min-height: 0;
    width: 1.1rem;
    height: 1.1rem;
    accent-color: var(--accent);
  }
  .time,
  .buttons {
    display: flex;
    gap: 0.4rem;
  }
</style>
