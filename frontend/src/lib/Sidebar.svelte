<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { page } from "$app/state";
  import { at } from "./at.ts";
  import { app, type Theme } from "./app.svelte.ts";
  import Bot from "./Bot.svelte";
  import { dayGroup } from "./format.ts";
  import Icon, { type IconName } from "./Icon.svelte";
  import { quick, shuffle } from "./motion.ts";
  import { canSee } from "./photo.ts";
  import { snap } from "./quick.ts";

  let filter = $state("");
  let search: HTMLInputElement;

  type Row = { key: string; heading?: string; chat?: (typeof app.chats)[number] };
  // Headings and chats share one list, so that a chat can glide from one group to another.
  const rows = $derived.by(() => {
    const wanted = filter.trim().toLowerCase();
    const list: Row[] = [];
    let group = "";
    for (const chat of app.chats) {
      if (!chat.title.toLowerCase().includes(wanted)) continue;
      const heading = dayGroup(chat.updated_at);
      if (heading !== group) list.push({ key: (group = heading), heading });
      list.push({ key: chat.id, chat });
    }
    return list;
  });

  const unseen = $derived(new Set(app.news.map((n) => n.id)));
  const counts: Record<string, number> = $derived({
    "/notifications": app.news.length,
    "/scheduled": app.news.filter((n) => n.kind === "scheduled").length,
  });

  type Page = { path: string; icon: IconName; label: string };
  const PAGES: Page[] = [
    { path: "/notifications", icon: "bell", label: "Notifications" },
    { path: "/scheduled", icon: "clock", label: "Scheduled" },
    { path: "/history", icon: "history", label: "History" },
    { path: "/files", icon: "file", label: "Files" },
  ];
  const SETTINGS: Page[] = [
    { path: "/connectors", icon: "plug", label: "Connectors" },
    { path: "/account", icon: "person", label: "Account" },
  ];
  const THEMES: { theme: Theme; icon: IconName; label: string }[] = [
    { theme: "light", icon: "sun", label: "Light" },
    { theme: "auto", icon: "auto", label: "Same as device" },
    { theme: "dark", icon: "moon", label: "Dark" },
  ];
  const current = (path: string) => (page.url.pathname === at(path) ? "page" : undefined);

  function onkeydown(event: KeyboardEvent) {
    if (!(event.ctrlKey || event.metaKey) || event.key !== "k") return;
    event.preventDefault();
    search.focus();
    search.select();
  }
</script>

<svelte:window {onkeydown} />

{#snippet link({ path, icon, label }: Page)}
  <a class="row" href={at(path)} aria-current={current(path)}>
    <Icon name={icon} /> <span>{label}</span>
    {#if counts[path]}<em>{counts[path]} new</em>{/if}
  </a>
{/snippet}

<!-- On a phone, the bar at the bottom opens either the part with the chats or the one with everything else. -->
<div class="wide">
  <a class="brand" href={at("/")} aria-label="Agent, start page"><Bot size={24} /> Agent</a>
  <div class="ask">
    <a class="button primary" href={at("/quick")}><Icon name="bolt" /> Quick prompt</a>
    {#if canSee().length}
      <a class="button icon" href={at("/photo")} onclick={snap} aria-label="Photo" title="Photo">
        <Icon name="camera" />
      </a>
    {/if}
  </div>
  {@render link({ path: "/", icon: "home", label: "Home" })}
</div>
<div class="more">
  {#each PAGES as entry (entry.path)}{@render link(entry)}{/each}
</div>
<div class="chats find">
  <label class="search">
    <Icon name="search" size={17} />
    <input
      type="search"
      placeholder="Find a chat"
      aria-label="Find a chat"
      aria-keyshortcuts="Control+K"
      bind:value={filter}
      bind:this={search}
    />
  </label>
  <a class="button icon" href={at("/new")} aria-label="New chat" title="New chat"><Icon name="plus" /></a>
</div>

<ul class="chats">
  {#each rows as { key, heading, chat } (key)}
    <li transition:slide={quick()} animate:flip={shuffle()}>
      {#if chat}
        <a class="row" href={at(`/chat/${chat.id}`)} aria-current={current(`/chat/${chat.id}`)}>
          <span>{chat.title}</span>
          {#if chat.waiting}
            <em>Asks you</em>
          {:else if chat.running}
            <i class="running" role="img" aria-label="Working"></i>
          {:else if unseen.has(chat.id)}
            <i class="unread" role="img" aria-label="New answer"></i>
          {/if}
        </a>
      {:else}
        <h2>{heading}</h2>
      {/if}
    </li>
  {:else}
    <li class="hint">{filter ? "No chat has that in its title." : "Your chats appear here."}</li>
  {/each}
</ul>

<div class="more">
  {#each SETTINGS as entry (entry.path)}{@render link(entry)}{/each}
  {#if app.installPrompt}
    <button class="ghost row install" onclick={() => app.act(() => app.install())}>
      <Icon name="download" /> Install app
    </button>
  {/if}
  <div class="themes" role="group" aria-label="Colours">
    {#each THEMES as { theme, icon, label } (theme)}
      <button
        class="ghost"
        aria-label={label}
        title={label}
        aria-pressed={app.theme === theme}
        onclick={() => app.setTheme(theme)}
      >
        <Icon name={icon} size={17} />
      </button>
    {/each}
  </div>
</div>

<style>
  /* The icons and words of all rows stand in two columns, and the brand keeps to them. */
  .brand {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    height: 2.4rem;
    margin-bottom: 0.7rem;
    padding: 0 0.6rem;
    font: 700 1.25rem var(--display);
    color: inherit;
    text-decoration: none;
  }
  .ask {
    display: flex;
    gap: 0.4rem;
    margin-bottom: 0.5rem;
  }
  .primary {
    flex: 1;
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding-inline: calc(0.7rem - 1px);
    font-weight: 600;
  }
  .wide,
  .more {
    display: grid;
    gap: 0.15rem;
  }
  .find {
    display: flex;
    gap: 0.4rem;
    margin: 0.6rem 0 0.2rem;
  }
  .search {
    display: flex;
    align-items: center;
    flex: 1;
    gap: 0.6rem;
    min-width: 0;
    padding: 0 0.7rem;
    color: var(--muted);
    border-radius: 11px;
    background: color-mix(in srgb, var(--ink) 6%, transparent);
  }
  .search input {
    width: 100%;
    min-width: 0;
    padding: 0.45rem 0;
    color: var(--ink);
    border: 0;
    outline: none;
    background: none;
  }
  .search:focus-within {
    outline: 2px solid var(--accent);
  }
  ul {
    flex: 1;
    min-height: 4rem;
    overflow-y: auto;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  h2 {
    margin: 0.7rem 0.7rem 0.2rem;
    font: 600 0.8rem var(--body);
    color: var(--muted);
  }
  li.hint {
    padding: 0.7rem;
  }
  .row {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.45rem 0.7rem;
    color: inherit;
    text-decoration: none;
    border-radius: 11px;
    transition: background 0.15s;
  }
  .row span {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .row:hover {
    background: color-mix(in srgb, var(--ink) 6%, transparent);
  }
  .row[aria-current] {
    font-weight: 600;
    background: color-mix(in srgb, var(--accent) 17%, transparent);
  }
  em {
    flex: none;
    padding: 0 0.5rem;
    font: 600 0.78rem/1.5 var(--body);
    color: var(--warm);
    border-radius: 99px;
    background: color-mix(in srgb, var(--warm) 16%, transparent);
  }
  .install {
    font-weight: 600;
    color: var(--accent);
  }
  i {
    flex: none;
    width: 0.55rem;
    height: 0.55rem;
    border-radius: 50%;
  }
  .unread {
    background: var(--accent);
  }
  .running {
    background: var(--warm);
    animation: pulse 1.1s ease-in-out infinite;
  }
  @media (max-width: 760px) {
    .wide {
      display: none;
    }
    .find {
      margin-top: 0;
    }
    .row {
      min-height: 3rem;
    }
  }
  @keyframes pulse {
    50% {
      transform: scale(0.55);
      opacity: 0.5;
    }
  }
  .themes {
    display: flex;
    gap: 0.2rem;
    margin-top: 0.5rem;
    padding: 0.2rem;
    border-radius: 12px;
    background: color-mix(in srgb, var(--ink) 6%, transparent);
  }
  .themes button {
    flex: 1;
    display: grid;
    place-content: center;
    min-height: 2rem;
    padding: 0;
    color: var(--muted);
  }
  .themes [aria-pressed="true"] {
    color: var(--ink);
    background: var(--surface);
  }
</style>
