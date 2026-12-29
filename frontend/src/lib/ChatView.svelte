<script lang="ts">
  import { onDestroy, untrack } from "svelte";
  import { goto } from "$app/navigation";
  import { api, type ChatSummary, type Conversation } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { Chat, postMessage } from "./chat.svelte.ts";
  import Composer from "./Composer.svelte";
  import Messages from "./Messages.svelte";

  // Without a conversation, this is a new chat. It is created when its first message is sent.
  let { conversation }: { conversation?: Conversation } = $props();

  const chat = untrack(() => conversation && new Chat(conversation));
  const path = chat ? `/chat/${chat.id}` : "/";
  app.chatPath = path;
  const draft = app.draft(path);
  draft.model ||= untrack(() => conversation?.model_id) ?? app.config?.default_model ?? "";
  onDestroy(() => chat?.close());

  const title = $derived(
    app.chats.find((c) => c.id === chat?.id)?.title ?? conversation?.title ?? "New chat",
  );
  let confirming = $state(false);

  async function send() {
    const { text, files } = draft;
    if (files.some((f) => !f.id)) throw new Error("Wait for the upload to finish");
    const ready = files.map((f) => ({ id: f.id!, name: f.name }));
    if (chat) {
      await chat.send(text, ready);
    } else {
      const body = { model_id: draft.model };
      const created = await api<ChatSummary>("/api/conversations", { method: "POST", body });
      try {
        await postMessage(created.id, text, ready);
      } catch (error) {
        await api(`/api/conversations/${created.id}`, { method: "DELETE" }).catch(() => {});
        throw error;
      }
      // The chat's own page picks up the answer that is now under way.
      await goto(`/chat/${created.id}`);
    }
    draft.text = "";
    draft.files = [];
    await app.loadChats();
  }

  async function setModel() {
    if (chat)
      await api(`/api/conversations/${chat.id}`, { method: "PATCH", body: { model_id: draft.model } });
  }

  async function remove() {
    if (!confirming) {
      confirming = true;
      setTimeout(() => (confirming = false), 4000);
      return;
    }
    await api(`/api/conversations/${chat!.id}`, { method: "DELETE" });
    await Promise.all([goto("/"), app.loadChats()]);
  }
</script>

<svelte:head><title>{title}</title></svelte:head>

<header>
  <h1>{title}</h1>
  <select aria-label="Model" bind:value={draft.model} onchange={() => app.act(setModel)}>
    {#each app.config?.models ?? [] as model (model.id)}
      <option value={model.id}>{model.label}</option>
    {/each}
  </select>
  {#if chat && !chat.runId}
    <button onclick={() => app.act(remove)}>{confirming ? "Really delete?" : "Delete"}</button>
  {/if}
</header>

<!-- Dropping a file is a shortcut for the Attach button. -->
<div
  class="body"
  role="presentation"
  ondragover={(event) => event.preventDefault()}
  ondrop={(event) => {
    event.preventDefault();
    if (event.dataTransfer) draft.upload(event.dataTransfer.files);
  }}
>
  {#if chat}
    <Messages {chat} />
  {:else}
    <p class="empty hint">Ask a question, or attach a file to work on.</p>
  {/if}
  <Composer {draft} running={!!chat?.runId} {send} stop={() => chat?.stop()} />
</div>

<style>
  header {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.6rem 1rem;
    border-bottom: 1px solid var(--line);
  }
  h1 {
    flex: 1;
    min-width: 0;
    margin: 0;
    font-size: 1rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .body {
    flex: 1;
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .empty {
    flex: 1;
    display: grid;
    place-content: center;
    margin: 0;
    padding: 1rem;
  }
</style>
