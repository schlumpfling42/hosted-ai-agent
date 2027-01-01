<script lang="ts">
  import "@fontsource-variable/bricolage-grotesque";
  import "@fontsource-variable/instrument-sans";
  import "../app.css";
  import { fade, fly } from "svelte/transition";
  import { afterNavigate, goto, onNavigate } from "$app/navigation";
  import { page } from "$app/state";
  import { prefersReducedMotion } from "svelte/motion";
  import { app } from "#lib/app.svelte.ts";
  import { at } from "#lib/at.ts";
  import Bot from "#lib/Bot.svelte";
  import Icon from "#lib/Icon.svelte";
  import { quick, rise } from "#lib/motion.ts";
  import { push } from "#lib/push.svelte.ts";
  import Sidebar from "#lib/Sidebar.svelte";
  import type { LayoutProps } from "./$types";

  let { children }: LayoutProps = $props();
  let open = $state(false);
  afterNavigate(() => (open = false));

  const isChat = (url?: URL) => url?.pathname === at("/new") || url?.pathname.startsWith(at("/chat/"));
  const isStart = (url?: { pathname: string }) =>
    ["/", "/quick", "/photo"].some((path) => url?.pathname === at(path)) ||
    url?.pathname.startsWith(at("/note/"));
  onNavigate(({ from, to }) => {
    // Chats have their own transitions, and a quick prompt opens over the start page.
    if (!document.startViewTransition || prefersReducedMotion.current) return;
    if (isChat(from?.url) && isChat(to?.url)) return;
    if (isStart(from?.url) && isStart(to?.url)) return;
    return new Promise<void>((resolve) => {
      document.startViewTransition(async () => {
        resolve();
        await new Promise((done) => setTimeout(done));
      });
    });
  });

  $effect(() => {
    app.paintFrame();
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    scheme.addEventListener("change", app.paintFrame);
    return () => scheme.removeEventListener("change", app.paintFrame);
  });

  // The chat list follows what happens elsewhere: other tabs, other devices, answers in the background.
  const working = $derived(
    [...app.chats, ...app.history, ...app.schedules.flatMap((s) => s.results)].some((c) => c.running),
  );
  $effect(() => {
    if (!app.config) return;
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      app.loadChats().catch(() => {});
      app.loadSchedules().catch(() => {});
      app.loadNews().catch(() => {});
      app.loadNotes().catch(() => {});
      if (app.history.some((e) => e.running)) app.loadHistory().catch(() => {});
    };
    const timer = setInterval(refresh, working ? 2500 : 30_000);
    document.addEventListener("visibilitychange", refresh);
    // The service worker got a push message, or someone pressed a notification.
    const hear = ({ data, ports }: MessageEvent<{ type: string; path?: string }>) => {
      if (data.type === "news") refresh();
      if (data.type !== "open") return;
      ports[0].postMessage("heard");
      app.act(() => goto(at(data.path!)));
    };
    navigator.serviceWorker?.addEventListener("message", hear);
    return () => {
      clearInterval(timer);
      navigator.serviceWorker?.removeEventListener("message", hear);
      document.removeEventListener("visibilitychange", refresh);
    };
  });

  $effect(() => {
    // Without a connection to the push service this fails, and the next start tries again.
    if (app.config) push.start(app.config.push_key).catch(() => {});
  });

  // Runs after the sign-in, so what was shared before it isn't lost.
  $effect(() => {
    if (!app.config) return;
    app.act(async () => {
      if ((await app.receiveShares()) && page.url.pathname !== at("/new")) await goto(at("/new"));
    });
  });

  /** The start page and the list itself show what is new without it. */
  const bell = $derived(
    app.news.length > 0 && !isStart(page.url) && page.url.pathname !== at("/notifications"),
  );

  const ERRORS: Record<string, string> = {
    not_allowed: "That Google account isn't allowed to use this service.",
    sign_in_failed: "The Google sign-in didn't finish. Please try again.",
    share_failed: "What you shared didn't arrive. Please attach it here instead.",
    connector_failed: "The connector sign-in didn't finish. Please try again.",
  };
  const error = $derived(ERRORS[page.url.searchParams.get("error") ?? ""]);
</script>

<svelte:window
  onbeforeinstallprompt={(event: Event) => {
    event.preventDefault();
    app.installPrompt = event as typeof app.installPrompt;
  }}
  ononline={() => app.offline && location.reload()}
/>

{#if app.offline}
  <main class="sign-in">
    <Bot size={120} mood="thinking" />
    <h1>I can't reach the server.</h1>
    <p class="hint">Check your connection. Your chats are safe on the server.</p>
    <button class="primary" onclick={() => location.reload()}>Try again</button>
  </main>
{:else if !app.config}
  <main class="sign-in">
    <Bot size={120} follow />
    <h1>Hi, I'm your agent.</h1>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <a class="button primary" href={at("/auth/login")} data-sveltekit-reload>Sign in with Google</a>
  </main>
{:else}
  <div class="app">
    <nav class={{ open }} aria-label="Main"><Sidebar /></nav>
    {#if open}
      <button class="scrim" aria-label="Close menu" onclick={() => (open = false)} transition:fade={quick()}
      ></button>
    {/if}
    <main class={{ working, bell }}>
      <button class="ghost icon toggle" aria-label="Menu" aria-expanded={open} onclick={() => (open = !open)}>
        <Icon name="menu" />
      </button>
      {#if !isStart(page.url)}
        <a class="button ghost icon home" href={at("/")} aria-label="Home" title="Home">
          <Icon name="home" />
        </a>
      {/if}
      {#if bell}
        <a
          class="button ghost icon news"
          href={at("/notifications")}
          aria-label="{app.news.length} new notifications"
          transition:fade={quick()}
        >
          <Icon name="bell" />
          <span class={{ asks: app.news[0].waiting }}>{app.news.length}</span>
        </a>
      {/if}
      {#if error}<p class="banner error" role="alert">{error}</p>{/if}
      {@render children()}
    </main>
  </div>
{/if}

{#if app.signIn}
  <dialog
    aria-labelledby="sign-in-title"
    onclose={() => (app.signIn = null)}
    {@attach (node) => node.showModal()}
  >
    <h2 id="sign-in-title">Sign in to {app.signIn.label}</h2>
    <p>You are about to continue to {app.signIn.host}. Go on only if you expect to sign in there.</p>
    <a class="button primary" href={app.signIn.url}>Continue to {app.signIn.host}</a>
    <button onclick={() => (app.signIn = null)}>Cancel</button>
  </dialog>
{/if}

{#if app.toast}
  <!-- As a popover it is also above an open dialog. -->
  <div
    class="toast"
    role="alert"
    popover="manual"
    transition:fly={rise(20)}
    {@attach (node) => node.showPopover()}
  >
    {app.toast}
  </div>
{/if}

<style>
  .sign-in {
    min-height: 100dvh;
    display: grid;
    place-content: center;
    justify-items: center;
    gap: 1.2rem;
    padding: 2rem;
    text-align: center;
  }
  .sign-in h1 {
    margin: 0;
    font-size: clamp(2.2rem, 8vw, 3.6rem);
    line-height: 1.1;
    letter-spacing: -0.03em;
  }
  .sign-in .hint {
    margin: 0;
  }
  .sign-in .error {
    max-width: 30rem;
    margin: 0;
  }

  .app {
    display: grid;
    grid-template-columns: 18rem minmax(0, 1fr);
    height: 100dvh;
    overflow: clip; /* Unlike hidden, nothing can scroll it by accident. */
  }
  nav {
    display: flex;
    flex-direction: column;
    gap: 0.15rem;
    min-height: 0;
    padding: calc(0.9rem + env(safe-area-inset-top)) 0.9rem calc(0.9rem + env(safe-area-inset-bottom));
    background: var(--sunken);
  }
  main:not(.sign-in) {
    view-transition-name: main;
    position: relative;
    isolation: isolate;
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    overflow: clip;
  }
  /* A soft light behind the page. It wakes up while the agent works. */
  main::before {
    content: "";
    position: absolute;
    inset: -30%;
    z-index: -1;
    background:
      radial-gradient(38% 32% at 30% 24%, color-mix(in srgb, var(--accent) 22%, transparent), transparent),
      radial-gradient(34% 30% at 74% 30%, color-mix(in srgb, var(--warm) 15%, transparent), transparent);
    opacity: 0.45;
    transition: opacity 1.2s;
    animation: drift 26s ease-in-out infinite alternate;
  }
  main.working::before {
    opacity: 1;
  }
  @keyframes drift {
    to {
      transform: translate(6%, 5%) rotate(9deg);
    }
  }
  .toggle,
  .home,
  .news,
  .scrim {
    display: none;
  }
  .news span {
    position: absolute;
    top: 0.1rem;
    right: 0.05rem;
    min-width: 1.15rem;
    padding: 0 0.3rem;
    font: 700 0.72rem/1.15rem var(--body);
    text-align: center;
    color: var(--on-accent);
    border-radius: 99px;
    background: var(--accent);
  }
  .news .asks {
    background: var(--warm);
  }
  .banner {
    margin: 0;
    padding: 0.8rem 1.25rem 0;
  }

  dialog {
    width: min(30rem, calc(100vw - 2rem));
    padding: 1.5rem;
    background: var(--surface);
    color: var(--ink);
    border: 1px solid var(--line);
    border-radius: 20px;
    box-shadow: var(--shadow);
    animation: arrive 0.25s cubic-bezier(0.2, 0.9, 0.3, 1.2);
  }
  @keyframes arrive {
    from {
      opacity: 0;
      transform: translateY(14px) scale(0.97);
    }
  }
  dialog::backdrop {
    background: rgb(0 0 0 / 0.45);
  }
  dialog h2 {
    margin: 0;
    font-size: 1.3rem;
  }
  .toast {
    position: fixed;
    inset: auto 1rem 7.5rem;
    z-index: 20;
    width: fit-content;
    max-width: 36rem;
    margin: 0 auto;
    padding: 0.7rem 1.2rem;
    border: 0;
    border-radius: 14px;
    background: var(--ink);
    color: var(--bg);
  }

  @media (max-width: 760px) {
    .app {
      grid-template-columns: minmax(0, 1fr);
    }
    .toggle {
      display: grid;
      position: absolute;
      top: 0.55rem;
      left: 0.6rem;
      z-index: 2;
    }
    .home {
      display: grid;
      position: absolute;
      top: 0.55rem;
      left: 3.1rem;
      z-index: 2;
      color: inherit;
    }
    /* The menu is out of sight here, so the page itself has to say that something is new. */
    .news {
      display: grid;
      position: absolute;
      top: 0.55rem;
      right: 0.6rem;
      z-index: 2;
      color: inherit;
    }
    /* Leaves room for the menu and home buttons and the bell. */
    main > :global(header) {
      padding-left: 6.2rem;
    }
    main.bell > :global(header) {
      padding-right: 3.5rem;
    }
    nav {
      position: fixed;
      inset: 0 auto 0 0;
      z-index: 9;
      width: min(19rem, 84vw);
      visibility: hidden;
      transform: translateX(-100%);
      transition:
        transform 0.28s cubic-bezier(0.2, 0.8, 0.3, 1),
        visibility 0.28s;
    }
    nav.open {
      visibility: visible;
      transform: none;
      box-shadow: var(--shadow);
    }
    .scrim {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 8;
      border: 0;
      border-radius: 0;
      background: rgb(0 0 0 / 0.4);
    }
    .scrim:active {
      transform: none;
    }
  }
</style>
