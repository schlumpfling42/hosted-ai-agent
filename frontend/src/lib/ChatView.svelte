<script lang="ts">
  import { untrack } from "svelte";
  import { fade } from "svelte/transition";
  import { goto } from "$app/navigation";
  import { api } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { at } from "./at.ts";
  import { forget, onScreen, type Chat } from "./chat.svelte.ts";
  import Composer from "./Composer.svelte";
  import Icon from "./Icon.svelte";
  import Messages from "./Messages.svelte";
  import { quick } from "./motion.ts";
  import Welcome from "./Welcome.svelte";

  let { chat }: { chat: Chat } = $props();

  const path = $derived(chat.id ? `/chat/${chat.id}` : "/new");
  const draft = $derived(app.draft(path));
  const title = $derived(app.chats.find((c) => c.id === chat.id)?.title ?? chat.title);
  let composer: Composer;
  let confirming = $state(false);
  let dragging = $state(false);

  $effect(() => {
    app.chatPath = path;
  });

  $effect(() => onScreen(chat));

  $effect(() => {
    draft.model ||= chat.modelId || app.config?.default_model || "";
  });

  $effect(() => {
    const shown = chat;
    untrack(() => {
      // It may have been open before, so catch up. Nothing changes on screen if nothing happened.
      app.act(() => shown.refresh());
      if (matchMedia("(hover: hover)").matches) composer.focus();
    });
    return () => untrack(shown.close);
  });

  async function send() {
    const from = draft;
    const { text, files } = from;
    chat.modelId = from.model;
    from.text = "";
    from.files = [];
    try {
      await chat.send(text, files, (id) => goto(at(`/chat/${id}`), { replace: true, reset: false }));
    } catch (error) {
      from.text ||= text;
      if (!from.files.length) from.files = files;
      throw error;
    }
  }

  async function setModel() {
    if (chat.id)
      await api(`/api/conversations/${chat.id}`, { method: "PATCH", body: { model_id: draft.model } });
  }

  async function rename(input: HTMLInputElement) {
    const wanted = input.value.trim().slice(0, 200);
    if (!wanted || wanted === title) {
      input.value = title;
      return;
    }
    const entry = app.chats.find((c) => c.id === chat.id);
    if (entry) entry.title = wanted;
    chat.title = wanted;
    await api(`/api/conversations/${chat.id}`, { method: "PATCH", body: { title: wanted } });
  }

  async function remove() {
    if (!confirming) {
      confirming = true;
      setTimeout(() => (confirming = false), 4000);
      return;
    }
    const id = chat.id!;
    app.chats = app.chats.filter((c) => c.id !== id);
    try {
      await goto(at("/new"));
      await api(`/api/conversations/${id}`, { method: "DELETE" });
      forget(id);
    } finally {
      await app.loadLists();
    }
  }

  const hasFiles = (event: DragEvent) => event.dataTransfer?.types.includes("Files");
</script>

<svelte:head><title>{chat.waiting ? "? " : chat.busy ? "● " : ""}{title}</title></svelte:head>

<svelte:window
  ondragover={(event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dragging = true;
  }}
  ondragleave={(event) => {
    if (!event.relatedTarget) dragging = false;
  }}
  ondrop={(event) => {
    dragging = false;
    if (!hasFiles(event)) return;
    event.preventDefault();
    draft.upload(event.dataTransfer!.files);
  }}
/>

<header>
  {#if chat.id}
    <input
      aria-label="Chat title"
      value={title}
      onblur={(event) => {
        const input = event.currentTarget;
        app.act(() => rename(input));
      }}
      onkeydown={(event) => {
        if (event.key === "Escape") event.currentTarget.value = title;
        if (event.key === "Enter" || event.key === "Escape") event.currentTarget.blur();
      }}
    />
    {#if !chat.busy}
      <button
        class={["ghost", { confirming }]}
        aria-label={confirming ? undefined : "Delete chat"}
        onclick={() => app.act(remove)}
      >
        {#if confirming}Delete chat and its files?{:else}<Icon name="trash" />{/if}
      </button>
    {/if}
  {/if}
</header>

<div class="stage">
  {#if chat.items.length || chat.id}
    {#key chat}
      <div class="layer" in:fade={quick()}><Messages {chat} /></div>
    {/key}
  {:else}
    <div class="layer">
      <Welcome
        typing={draft.text !== ""}
        pick={(text) => {
          draft.text = text;
          composer.focus();
        }}
      />
    </div>
  {/if}
</div>
<Composer
  bind:this={composer}
  {draft}
  running={chat.busy}
  send={() => app.act(send)}
  stop={() => chat.stop()}
  {setModel}
/>

{#if dragging}
  <div class="drop" transition:fade={quick()}><Icon name="clip" size={36} />Drop to attach</div>
{/if}

<style>
  header {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    min-height: 3.6rem;
    padding: 0.5rem 1rem 0.5rem 1.25rem;
  }
  :global(.stage + form) {
    padding-bottom: max(1rem, var(--edge, env(safe-area-inset-bottom)));
  }
  input {
    flex: 1;
    min-width: 0;
    margin-left: -0.6rem;
    padding: 0.3rem 0.6rem;
    font-family: var(--display);
    font-weight: 650;
    text-overflow: ellipsis;
    background: none;
    border-color: transparent;
  }
  input:hover {
    border-color: var(--line);
  }
  header button {
    display: grid;
    place-content: center;
  }
  .confirming {
    color: var(--bad);
  }
  .stage {
    position: relative;
    flex: 1;
    min-height: 0;
  }
  .layer {
    position: absolute;
    inset: 0;
  }
  .drop {
    position: fixed;
    inset: 0.75rem;
    z-index: 10;
    display: grid;
    place-content: center;
    justify-items: center;
    gap: 0.6rem;
    font: 650 1.4rem var(--display);
    color: var(--accent);
    border: 2px dashed var(--accent);
    border-radius: 24px;
    background: color-mix(in srgb, var(--bg) 88%, transparent);
    pointer-events: none;
  }
</style>
