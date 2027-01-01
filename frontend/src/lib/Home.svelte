<!-- The start page: a tile for each thing that the agent can be used for. A new kind of work is one more tile. -->
<script lang="ts">
  import { fly } from "svelte/transition";
  import { goto } from "$app/navigation";
  import type { ChatSummary } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { at } from "./at.ts";
  import Bot from "./Bot.svelte";
  import { soon, when } from "./format.ts";
  import Icon, { type IconName } from "./Icon.svelte";
  import { rise } from "./motion.ts";
  import NewsList from "./NewsList.svelte";
  import { canSee, pickPhoto } from "./photo.ts";
  import { push } from "./push.svelte.ts";

  /** How much of what is new fits above the tiles on a phone. */
  const SHOWN = 3;
  const SHOWN_NOTES = 2;

  /** A file that someone only uploaded for a chat isn't a note to come back to, unless it has things to tick. */
  const notes = $derived(app.notes.filter((n) => n.generated || n.done + n.open).slice(0, SHOWN_NOTES));

  type Tile = {
    path: string;
    icon: IconName;
    title: string;
    text: string;
    /** Happens instead of opening the page right away. */
    press?: () => void;
    /** The newest entry, and where it is. */
    last?: { path: string; title: string; status: string; live?: boolean };
  };

  /** A result that nobody has read comes first, and otherwise what runs next. */
  const scheduled = $derived.by(() => {
    const results = app.schedules.flatMap((s) => s.results);
    results.sort((a, b) => b.created_at.localeCompare(a.created_at));
    const result =
      results.find((r) => r.waiting) ?? results.find((r) => r.running) ?? results.find((r) => r.unread);
    if (result) {
      const status = result.waiting
        ? "Waiting for your answer"
        : result.running
          ? "Working on it"
          : "New result";
      return { path: `/scheduled/${result.id}`, title: result.title, status, live: true };
    }
    const [next] = app.schedules
      .filter((s) => s.next_run_at)
      .sort((a, b) => a.next_run_at!.localeCompare(b.next_run_at!));
    return next && { path: "/scheduled", title: next.title, status: `Next: ${soon(next.next_run_at!)}` };
  });

  /** Prefers what needs attention over what is only newer. */
  function newest<T extends ChatSummary>(entries: T[], path: (entry: T) => string) {
    const entry = entries.find((e) => e.waiting) ?? entries.find((e) => e.running) ?? entries[0];
    const status = entry?.waiting ? "Waiting for your answer" : entry?.running ? "Working on it" : "Last";
    return entry && { path: path(entry), title: entry.title, status, live: status !== "Last" };
  }

  /** Opens the camera at once. Browsers allow that only as part of the press. */
  const photo: Tile = {
    path: "/photo",
    icon: "camera",
    title: "Photo",
    text: "Snap something and ask about it",
    press: () =>
      pickPhoto(true, async (taken) => {
        app.photo = taken;
        await goto(at("/photo"));
      }),
  };

  const tiles: Tile[] = $derived([
    {
      path: "/quick",
      icon: "bolt",
      title: "Quick prompt",
      text: "One request, done right away",
      last: newest(app.history, (e) => (e.running ? "/quick" : "/history")),
    },
    ...(canSee().length ? [photo] : []),
    {
      path: "/new",
      icon: "chat",
      title: "Chat",
      text: "Longer work, with files",
      last: newest(app.chats, (c) => `/chat/${c.id}`),
    },
    {
      path: "/scheduled",
      icon: "clock",
      title: "Scheduled",
      text: "Done by itself, at set times",
      last: scheduled,
    },
  ]);
</script>

<svelte:head><title>Agent</title></svelte:head>

<div class="home">
  <div class={["bot", { busy: app.news.length }]}><Bot size={88} follow /></div>
  <h1>What can I do for you?</h1>
  {#if app.news.length}
    <section aria-label="New for you">
      <NewsList entries={app.news.slice(0, SHOWN)} />
      {#if app.news.length > SHOWN}
        <a class="all" href={at("/notifications")}>Show all {app.news.length}</a>
      {/if}
    </section>
  {/if}
  {#if notes.length}
    <section class="notes" aria-label="Lists and notes">
      {#each notes as { id, title, done, open, next, changed_at } (id)}
        <a href={at(`/note/${id}`)}>
          <span class="mark"><Icon name={done + open ? "list" : "text"} /></span>
          <span class="what">
            <strong>{title}</strong>
            <span class="hint">
              {next ? `Next: ${next}` : done ? "All done" : when(changed_at)}
            </span>
          </span>
          {#if done + open}<span class="count">{done} of {done + open}</span>{/if}
        </a>
      {/each}
    </section>
  {/if}
  {#if push.offered && (app.chats.length || app.schedules.length)}
    <div class="offer">
      <Icon name="bell" />
      <span>Get a notification when an answer is there and you aren't looking?</span>
      <div>
        <button class="primary" onclick={() => app.act(() => push.switchOn())}>Turn on</button>
        <button class="ghost" onclick={() => push.decline()}>Not now</button>
      </div>
    </div>
  {/if}
  <ul class={["tiles", { four: tiles.length === 4 }]}>
    {#each tiles as { path, icon, title, text, press, last }, i (path)}
      <li in:fly|global={{ ...rise(16), delay: 60 * i }}>
        <a
          class="open"
          href={at(path)}
          onclick={(event) => {
            if (!press || event.ctrlKey || event.metaKey || event.shiftKey) return;
            event.preventDefault();
            press();
          }}
        >
          <span class="icon"><Icon name={icon} size={26} /></span>
          <strong>{title}</strong>
          <span class="hint">{text}</span>
        </a>
        {#if last}
          <a class="last" href={at(last.path)}>
            <span class={["status", { live: last.live }]}>{last.status}</span>
            <span class="title">{last.title}</span>
          </a>
        {/if}
      </li>
    {/each}
  </ul>
</div>

<style>
  .home {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: grid;
    align-content: safe center;
    justify-items: center;
    gap: 1.3rem;
    padding: 4rem 1.25rem 2rem;
  }
  h1 {
    margin: 0;
    font-size: clamp(1.7rem, 5vw, 2.6rem);
    line-height: 1.2;
    letter-spacing: -0.02em;
    text-align: center;
  }
  /* On a phone, what is new takes its place, so that the tiles stay within reach. */
  @media (max-width: 760px) {
    .home {
      padding-top: 1.75rem;
    }
    .bot.busy {
      display: none;
    }
  }
  section,
  .offer {
    width: min(38rem, 100%);
  }
  .notes {
    overflow: clip; /* Unlike hidden, this doesn't let the grid squeeze it when the page is full. */
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 22px;
    box-shadow: var(--shadow);
  }
  .notes a {
    display: flex;
    align-items: center;
    gap: 0.9rem;
    padding: 0.75rem 1.1rem;
    line-height: 1.4;
  }
  .notes a + a {
    border-top: 1px solid var(--line);
  }
  .notes a:hover {
    background: color-mix(in srgb, var(--ink) 5%, transparent);
  }
  .mark {
    display: grid;
    color: var(--accent);
  }
  .what {
    flex: 1;
    min-width: 0;
    display: grid;
  }
  .what > * {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .what strong {
    font: 600 1rem/1.4 var(--body);
  }
  .count {
    flex: none;
    font-size: 0.9rem;
    font-variant-numeric: tabular-nums;
    color: var(--muted);
  }
  .all {
    display: block;
    padding: 0.6rem 0.9rem 0;
    color: var(--accent);
  }
  .offer {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem 0.7rem;
    padding: 0.7rem 0.9rem;
    line-height: 1.4;
    border: 1px dashed var(--line);
    border-radius: 16px;
  }
  .offer span {
    flex: 1 1 14rem;
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(9.5rem, 1fr));
    gap: 0.9rem;
    width: min(38rem, 100%);
    margin: 0.6rem 0 0;
    padding: 0;
    list-style: none;
  }
  .tiles.four {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  @media (min-width: 1000px) {
    .tiles.four {
      grid-template-columns: repeat(4, minmax(0, 1fr));
      width: min(46rem, 100%);
    }
  }
  .tiles li {
    display: flex;
    flex-direction: column;
    min-width: 0;
    overflow: hidden;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 22px;
    box-shadow: var(--shadow);
    transition: border-color 0.15s;
  }
  .tiles li:hover {
    border-color: var(--accent);
  }
  a {
    color: inherit;
    text-decoration: none;
  }
  a:focus-visible {
    outline-offset: -3px;
    border-radius: 22px;
  }
  .open {
    flex: 1;
    display: grid;
    align-content: start;
    gap: 0.15rem;
    padding: 1.1rem 1.1rem 1rem;
  }
  .open .icon {
    width: 3rem;
    height: 3rem;
    margin-bottom: 0.7rem;
    border-radius: 14px;
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 15%, transparent);
  }
  strong {
    font: 650 1.2rem/1.3 var(--display);
  }
  .last {
    display: grid;
    padding: 0.6rem 1.1rem 0.75rem;
    font-size: 0.9rem;
    line-height: 1.4;
    border-top: 1px solid var(--line);
  }
  .last:hover {
    background: color-mix(in srgb, var(--ink) 5%, transparent);
  }
  .status {
    font-size: 0.8rem;
    color: var(--muted);
  }
  .status.live {
    font-weight: 600;
    color: var(--warm);
  }
  .title {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
