<!-- The bar at the bottom of a phone. Home is always one press away, and its number says that something is new there. -->
<script lang="ts">
  import { goto } from "$app/navigation";
  import { page } from "$app/state";
  import { app } from "./app.svelte.ts";
  import { at } from "./at.ts";
  import Icon from "./Icon.svelte";

  const open = $derived(page.state.menu);

  /**
   * Someone has just left a text box. The bar waits a moment before it comes back. Otherwise the press that did it, such
   * as on Send, would miss, because the bar pushes the button away before the press counts.
   */
  let leaving = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  function onfocusout({ target }: FocusEvent) {
    if (!(target as Element).matches("input, textarea")) return;
    leaving = true;
    clearTimeout(timer);
    timer = setTimeout(() => (leaving = false), 300);
  }

  const here = $derived.by(() => {
    const path = page.url.pathname;
    if (path === at("/new") || path.startsWith(at("/chat/"))) return "chats";
    const isStart = ["/", "/quick", "/photo"].some((p) => path === at(p)) || path.startsWith(at("/note/"));
    return isStart ? "home" : "more";
  });
  const shown = $derived(open ?? here);
  const toggle = (menu: "chats" | "more") =>
    open === menu ? history.back() : goto(page.url.href, { state: { menu }, shallow: true, replace: !!open });
</script>

<svelte:window {onfocusout} />

<nav aria-label="Shortcuts" class={{ leaving }}>
  <a
    href={at("/")}
    class={{ on: shown === "home" }}
    aria-label={app.news.length ? `Home, ${app.news.length} new` : undefined}
    aria-current={here === "home" ? "page" : undefined}
  >
    <span>
      <Icon name="home" size={22} />
      {#if app.news.length}
        <em class={{ asks: app.news[0].waiting }}>{app.news.length}</em>
      {/if}
    </span>
    Home
  </a>
  <button class={{ on: shown === "chats" }} aria-expanded={open === "chats"} onclick={() => toggle("chats")}>
    <span><Icon name="chat" size={22} /></span> Chats
  </button>
  <a href={at("/quick")}><span><Icon name="bolt" size={22} /></span> Quick</a>
  <button class={{ on: shown === "more" }} aria-expanded={open === "more"} onclick={() => toggle("more")}>
    <span><Icon name="menu" size={22} /></span> More
  </button>
</nav>

<style>
  nav {
    display: none;
  }
  @media (max-width: 760px) {
    nav {
      position: relative;
      z-index: 10;
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      height: var(--bar);
      padding: 0 0.5rem env(safe-area-inset-bottom);
      background: var(--sunken);
      border-top: 1px solid var(--line);
    }
  }
  /* While someone types, the keyboard takes its place. */
  @media (max-width: 760px) and (max-height: 34rem) {
    nav.leaving,
    :global(.app:has(:is(input, textarea):focus)) > nav {
      display: none;
    }
  }
  a,
  button {
    display: grid;
    align-content: center;
    justify-items: center;
    gap: 0.1rem;
    padding: 0;
    font: 500 0.75rem/1.3 var(--body);
    color: var(--muted);
    text-decoration: none;
    background: none;
    border: 0;
  }
  span {
    position: relative;
    display: grid;
    padding: 0.2rem 1rem;
    border-radius: 99px;
    transition: background 0.2s;
  }
  .on {
    font-weight: 650;
    color: var(--ink);
  }
  .on span {
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 17%, transparent);
  }
  em {
    position: absolute;
    top: -0.15rem;
    left: calc(50% + 0.3rem);
    min-width: 1.1rem;
    padding: 0 0.25rem;
    font: 700 0.7rem/1.1rem var(--body);
    text-align: center;
    color: var(--on-accent);
    border-radius: 99px;
    background: var(--accent);
  }
  .asks {
    background: var(--warm);
  }
</style>
