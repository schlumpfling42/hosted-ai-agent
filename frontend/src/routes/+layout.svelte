<script lang="ts">
  import "../app.css";
  import { afterNavigate } from "$app/navigation";
  import { page } from "$app/state";
  import { app } from "#lib/app.svelte.ts";
  import type { LayoutProps } from "./$types";

  let { children }: LayoutProps = $props();
  let open = $state(false);
  afterNavigate(() => (open = false));

  const ERRORS: Record<string, string> = {
    not_allowed: "That Google account isn't allowed to use this service.",
    sign_in_failed: "The Google sign-in didn't finish. Please try again.",
    connector_failed: "The connector sign-in didn't finish. Please try again.",
  };
  const error = $derived(ERRORS[page.url.searchParams.get("error") ?? ""]);
  const current = (path: string) => (page.url.pathname === path ? "page" : undefined);
</script>

{#if !app.config}
  <main class="welcome">
    <h1>Agent</h1>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <a class="button primary" href="/auth/login" data-sveltekit-reload>Sign in with Google</a>
  </main>
{:else}
  <div class="app">
    <nav class={{ open }} aria-label="Main">
      <a class="button primary" href="/">New chat</a>
      <ul class="chats">
        {#each app.chats as chat (chat.id)}
          <li>
            <a class="button" href="/chat/{chat.id}" aria-current={current(`/chat/${chat.id}`)}>
              {chat.title}
            </a>
          </li>
        {/each}
      </ul>
      <a class="button" href="/files" aria-current={current("/files")}>Files</a>
      <a class="button" href="/connectors" aria-current={current("/connectors")}>Connectors</a>
      <a class="button" href="/account" aria-current={current("/account")}>Account</a>
    </nav>
    <main>
      <button class="toggle" aria-expanded={open} onclick={() => (open = !open)}>☰ Menu</button>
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

{#if app.toast}<div class="toast" role="alert">{app.toast}</div>{/if}

<style>
  .welcome {
    min-height: 100dvh;
    display: grid;
    place-content: center;
    justify-items: start;
    padding: 2rem;
  }
  .welcome h1 {
    margin: 0 0 1rem;
    font-size: 2.2rem;
  }
  .welcome .error {
    max-width: 30rem;
    margin-top: 0;
  }

  .app {
    display: grid;
    grid-template-columns: 17rem minmax(0, 1fr);
    height: 100dvh;
  }
  nav {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    min-height: 0;
    padding: 0.75rem;
    background: var(--side);
    border-right: 1px solid var(--line);
  }
  nav .button:not(.primary) {
    background: none;
    border-color: transparent;
  }
  nav .button[aria-current]:not(.primary) {
    background: var(--card);
    border-color: var(--line);
  }
  .chats {
    flex: 1;
    overflow-y: auto;
    list-style: none;
    margin: 0.4rem 0;
    padding: 0;
  }
  .chats .button {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  main {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
  }
  .toggle {
    display: none;
  }
  .banner {
    margin: 0;
    padding: 0.6rem 1rem;
    border-bottom: 1px solid var(--line);
  }

  dialog {
    width: min(30rem, calc(100vw - 2rem));
    background: var(--bg);
    color: var(--text);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 1.25rem;
  }
  dialog::backdrop {
    background: rgb(0 0 0 / 0.45);
  }
  dialog h2 {
    margin: 0;
    font-size: 1.15rem;
  }
  .toast {
    position: fixed;
    bottom: 6rem;
    left: 50%;
    transform: translateX(-50%);
    z-index: 5;
    max-width: calc(100vw - 2rem);
    padding: 0.6rem 1rem;
    border-radius: 8px;
    background: var(--text);
    color: var(--bg);
  }

  @media (max-width: 720px) {
    .app {
      grid-template-columns: minmax(0, 1fr);
    }
    .toggle {
      display: block;
      align-self: start;
      margin: 0.6rem 1rem 0;
    }
    nav {
      display: none;
      position: fixed;
      inset: 3.6rem 25% 0 0;
      z-index: 3;
    }
    nav.open {
      display: flex;
    }
  }
</style>
