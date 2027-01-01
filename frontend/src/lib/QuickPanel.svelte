<!--
  A quick prompt: a small panel over the start page that shows only what matters right now, which is the question or the
  result. It has its own address, so the back button closes it too. With `photos` it is about a photo.
-->
<script lang="ts">
  import { onMount, untrack } from "svelte";
  import { fly } from "svelte/transition";
  import { afterNavigate, goto } from "$app/navigation";
  import { api, type Conversation } from "./api.ts";
  import ActivityLine from "./ActivityLine.svelte";
  import { app } from "./app.svelte.ts";
  import Ask from "./Ask.svelte";
  import { at } from "./at.ts";
  import { Chat, onScreen } from "./chat.svelte.ts";
  import Composer from "./Composer.svelte";
  import CopyButton from "./CopyButton.svelte";
  import Icon from "./Icon.svelte";
  import Markdown from "./Markdown.svelte";
  import { rise } from "./motion.ts";
  import { canSee, pickPhoto, sent, store, SUGGESTIONS, type Photo } from "./photo.ts";
  import { continueAsChat } from "./quick.ts";
  import ToolCall from "./ToolCall.svelte";

  type Props = {
    /** One that is still going. */
    running?: Conversation;
    photos?: boolean;
  };
  let { running, photos = false }: Props = $props();
  let chat = $state.raw(untrack(() => new Chat(running, true)));
  let dialog: HTMLDialogElement;
  let done = $state<HTMLButtonElement>();
  let composer = $state<Composer>();
  let cameFromApp = false;
  let pressedOutside = false;
  let photo = $state.raw<Photo | null>(untrack(() => (photos ? app.photo : sent(running))));
  app.photo = null;
  let uploading = $state(false);
  let closed = false;
  const draft = app.draft(untrack(() => (photos ? "/photo" : "/quick")));
  const models = $derived(photos || photo ? canSee() : (app.config?.models ?? []));
  const choice = [draft.model, app.config?.default_model];
  draft.model = untrack(() => (models.find((m) => choice.includes(m.id)) ?? models[0])?.id ?? "");
  const name = $derived(photos ? "Photo" : "Quick prompt");

  const over = $derived(chat.id !== null && !chat.busy);
  const request = $derived.by(() => {
    const first = chat.items[0];
    const block = first?.kind === "user" ? first.blocks.find((b) => b.type === "text") : undefined;
    return block?.type === "text" ? block.text : "";
  });
  const last = $derived(chat.items.at(-1));
  const notices = $derived(chat.items.filter((i) => i.kind === "notice"));
  const calls = $derived(chat.items.filter((i) => i.kind === "call"));

  afterNavigate(({ from }) => (cameFromApp = from !== null));

  onMount(() => {
    dialog.showModal();
    return () => app.act(dismissed);
  });

  $effect(() => {
    if (composer && matchMedia("(hover: hover)").matches) composer.focus();
  });

  $effect(() => onScreen(chat));

  // What had the focus is gone when the result appears, so Enter closes the panel then.
  $effect(() => done?.focus());

  /** Nothing waits for an answer behind a closed panel. Work that needs no answer goes on. */
  async function dismissed() {
    closed = true;
    const stopping = chat.question || chat.waiting ? chat.stop() : undefined;
    chat.close();
    await stopping;
    await app.loadHistory();
  }

  /** Every way to close the panel ends here or in the dialog's own closing, which does the same. */
  const dismiss = () => dialog.close();

  /** Goes back to where the panel was opened. */
  const leave = () => (cameFromApp ? history.back() : goto(at("/"), { replace: true }));

  const isOutside = (event: Event) => event.target === dialog;

  function another() {
    chat = new Chat(undefined, true);
  }

  const take = (camera: boolean) => pickPhoto(camera, (taken) => void (photo = taken));

  function suggest(text: string) {
    draft.text = text;
    app.act(send);
  }

  /** The photo leaves this device only together with a request. */
  async function uploaded() {
    if (!photo) return [];
    uploading = true;
    try {
      photo = await store(photo);
      return [photo];
    } finally {
      uploading = false;
    }
  }

  /** Sends an answer if the agent asked something, and the request otherwise. */
  async function send() {
    const { text } = draft;
    draft.text = "";
    try {
      if (chat.question) return await chat.reply(text);
      chat.modelId = draft.model;
      const files = await uploaded();
      if (closed) {
        for (const { id } of files) await api(`/api/files/${id}`, { method: "DELETE" });
        return;
      }
      await chat.send(text, files, () => {});
    } catch (error) {
      draft.text ||= text;
      throw error;
    }
  }
</script>

{#snippet picture()}
  {#if photo}
    <img class={["photo", { small: chat.items.length }]} src={photo.preview} alt="What you asked about" />
  {/if}
{/snippet}

<svelte:head>
  <title>{chat.question || chat.waiting ? "? " : chat.busy ? "● " : ""}{name}</title>
</svelte:head>

<!-- Pressing outside counts only if it also started there, and not at the end of selecting text. -->
<dialog
  bind:this={dialog}
  aria-labelledby="quick-title"
  onclose={leave}
  onpointerdown={(event) => (pressedOutside = isOutside(event))}
  onclick={(event) => pressedOutside && isOutside(event) && dismiss()}
>
  <div class="panel">
    <header>
      <Icon name={photos || photo ? "camera" : "bolt"} size={18} />
      <h2 id="quick-title">{request || name}</h2>
      <button class="ghost icon" aria-label="Close" onclick={dismiss}>
        <Icon name="close" />
      </button>
    </header>

    {#if chat.items.length}
      <div class="now">
        {@render picture()}
        {#each notices as { text, signIn }, i (i)}
          <p class="notice">
            <span class="hint">{text}</span>
            {#if signIn}<button onclick={() => app.act(() => app.startSignIn(signIn))}>Sign in</button>{/if}
          </p>
        {/each}
        {#if chat.question}
          {#key chat.question.question_id}
            <div class="question" role="status" in:fly={rise(8)}>
              <Markdown source={chat.question.text} />
            </div>
          {/key}
          <div class="actions" role="group" aria-label="Answers">
            {#each chat.question.options as option, i (i)}
              <button class={{ primary: i === 0 }} onclick={() => app.act(() => chat.reply(option))}>
                {option}
              </button>
            {/each}
          </div>
        {:else if chat.waiting}
          {#each calls as { call, approval } (call.id)}
            {#if approval}
              <Ask {call} {approval} answer={(decision) => chat.answer(approval, decision)} />
            {/if}
          {/each}
        {:else if chat.busy}
          <div class="working">
            <ActivityLine {chat} />
            <button class="ghost" onclick={() => app.act(() => chat.stop())}>Stop</button>
          </div>
        {:else}
          <div class={["result", { long: photo }]} role="status" in:fly={rise(8)}>
            {#if last?.kind === "answer"}<Markdown source={last.text} />{/if}
            {#if last?.kind === "error"}<p class="error">{last.text}</p>{/if}
          </div>
          {#each calls as { call, result } (call.id)}
            {#if result?.files?.length}<ToolCall {call} {result} running={false} />{/if}
          {/each}
          {#if over}
            {#if photo && last?.kind === "answer"}
              <div><CopyButton text={last.text} label="Copy answer" /></div>
            {/if}
            <div class="actions">
              <button class="ghost" onclick={another}>{photo ? "Ask more about it" : "Ask another"}</button>
              <button class="ghost" onclick={() => app.act(() => continueAsChat(chat.id!))}>
                Continue as a chat
              </button>
              <button class="primary done" bind:this={done} onclick={dismiss}>Done</button>
            </div>
          {/if}
        {/if}
      </div>
    {/if}

    {#if !chat.items.length && (photos || photo)}
      <div class="setup">
        {@render picture()}
        {#if uploading}
          <p class="before hint" role="status">Sending the photo</p>
        {:else if !models.length}
          <p class="before hint">The model on this server can't look at pictures.</p>
        {:else}
          <div class="before actions">
            <button class={{ primary: !photo }} onclick={() => take(true)}>
              {photo ? "Take another" : "Take a photo"}
            </button>
            <button onclick={() => take(false)}>Choose a picture</button>
          </div>
          {#if photo}
            <div class="before actions" role="group" aria-label="Suggestions">
              {#each SUGGESTIONS as text (text)}
                <button class="suggestion" onclick={() => suggest(text)}>{text}</button>
              {/each}
            </div>
          {/if}
        {/if}
      </div>
    {/if}
    {#if chat.question || (!chat.items.length && !uploading && (photo || !photos))}
      <Composer
        bind:this={composer}
        {draft}
        running={false}
        send={() => app.act(send)}
        stop={() => chat.stop()}
        placeholder={chat.question
          ? "Or say it another way"
          : photo
            ? "What should I do with it?"
            : "Ask for one thing"}
        {models}
        files={false}
      />
    {/if}
  </div>
</dialog>

<style>
  dialog {
    width: min(34rem, 100vw - 2rem);
    max-width: none;
    margin: 16vh auto auto;
    padding: 0;
    color: var(--ink);
    background: var(--bg);
    border: 1px solid var(--line);
    border-radius: 26px;
    box-shadow: var(--shadow);
    animation: arrive 0.24s cubic-bezier(0.2, 0.9, 0.3, 1.1);
  }
  dialog::backdrop {
    background: rgb(0 0 0 / 0.5);
    backdrop-filter: blur(3px);
    animation: dim 0.24s;
  }
  @keyframes arrive {
    from {
      opacity: 0;
      transform: translateY(var(--from, -14px)) scale(0.98);
    }
  }
  @keyframes dim {
    from {
      opacity: 0;
    }
  }
  .panel {
    display: flex;
    flex-direction: column;
    max-height: 82dvh;
  }
  header {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.7rem 0.7rem 0.5rem 1.25rem;
    color: var(--muted);
  }
  h2 {
    flex: 1;
    min-width: 0;
    margin: 0;
    overflow: hidden;
    font: 500 0.98rem/1.4 var(--body);
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .now {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 1rem;
    overflow-y: auto;
    padding: 0.2rem 1.25rem 1.25rem;
  }
  /* Scrolls on a small screen, so that the message box stays in view. */
  .setup {
    min-height: 0;
    overflow-y: auto;
  }
  .photo {
    display: block;
    max-width: calc(100% - 2.5rem);
    max-height: 26dvh;
    margin: 0.2rem auto 1rem;
    border-radius: 16px;
  }
  .photo.small {
    max-width: 100%;
    max-height: 7rem;
    margin: 0;
    border-radius: 12px;
  }
  .before {
    margin: 0;
    padding: 0 1.25rem 1rem;
  }
  .suggestion {
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    border-color: transparent;
  }
  .question,
  .result {
    font-size: 1.2rem;
    line-height: 1.45;
  }
  .question :global(p),
  .result :global(p),
  .notice {
    margin: 0;
  }
  .result.long {
    font-size: 1.05rem;
    line-height: 1.55;
  }
  .result.long :global(p + p),
  .result.long :global(:is(ul, ol, pre, table) + p) {
    margin-top: 0.8rem;
  }
  .result:empty {
    display: none;
  }
  .notice {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem;
  }
  .working {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }
  .done {
    margin-left: auto;
  }
  .actions:empty {
    display: none;
  }
  .actions button {
    border-radius: 99px;
  }
  /* On a phone it comes from the bottom, where the thumb is. */
  @media (max-width: 760px) {
    dialog {
      --from: 40px;
      width: 100vw;
      margin: auto 0 0;
      border-width: 1px 0 0;
      border-radius: 26px 26px 0 0;
    }
    .now {
      padding-bottom: max(1.25rem, env(safe-area-inset-bottom));
    }
  }
</style>
