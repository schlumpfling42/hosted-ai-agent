<!-- A quick prompt: one request, a few short questions at most, and done. -->
<script lang="ts">
  import { onMount, untrack } from "svelte";
  import { fade, fly } from "svelte/transition";
  import { goto } from "$app/navigation";
  import { app } from "#lib/app.svelte.ts";
  import { at } from "#lib/at.ts";
  import Bot from "#lib/Bot.svelte";
  import { Chat } from "#lib/chat.svelte.ts";
  import Composer from "#lib/Composer.svelte";
  import Icon from "#lib/Icon.svelte";
  import Messages from "#lib/Messages.svelte";
  import { quick, rise } from "#lib/motion.ts";
  import { continueAsChat } from "#lib/quick.ts";
  import QuickList from "#lib/QuickList.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
  let chat = $state.raw(untrack(() => new Chat(data.running ?? undefined, true)));
  let composer: Composer;
  const draft = app.draft("/quick");
  draft.model ||= app.config?.default_model ?? "";
  const over = $derived(chat.id !== null && !chat.busy);

  const focus = () => {
    if (matchMedia("(hover: hover)").matches) composer.focus();
  };
  onMount(() => {
    focus();
    return () => chat.close();
  });
  $effect(() => {
    if (chat.question) focus();
  });

  function clear() {
    chat = new Chat(undefined, true);
    focus();
  }

  /** Sends an answer if the agent asked something, and a new request otherwise. */
  async function send() {
    const { text } = draft;
    draft.text = "";
    try {
      if (chat.question) return await chat.reply(text);
      if (over) chat = new Chat(undefined, true);
      chat.modelId = draft.model;
      await chat.send(text, [], () => {});
    } catch (error) {
      draft.text ||= text;
      throw error;
    }
  }

  /** Takes along what is already written. */
  function startChat() {
    const target = app.draft("/new");
    if (draft.text.trim()) {
      target.text = [target.text.trimEnd(), draft.text].filter(Boolean).join("\n");
      draft.text = "";
    }
    return goto(at("/new"));
  }
</script>

<svelte:head>
  <title>{chat.question || chat.waiting ? "? " : chat.busy ? "● " : ""}Quick prompt</title>
</svelte:head>

<header>
  <button class="ghost" onclick={() => app.act(startChat)}><Icon name="plus" /> New chat</button>
</header>

<div class="stage">
  {#if chat.items.length}
    {#key chat}
      <div class="layer" in:fade={quick()}><Messages {chat} /></div>
    {/key}
  {:else}
    <div class="layer start" in:fade={quick()}>
      <Bot size={96} follow mood={draft.text ? "writing" : "idle"} />
      <h2>What can I do for you?</h2>
      {#if app.history.length}
        <section aria-label="Recent quick prompts">
          <QuickList entries={app.history.slice(0, 3)} />
          <a href={at("/history")}>All quick prompts</a>
        </section>
      {:else}
        <p class="hint">Ask for one thing, such as “Turn off the kitchen light”.</p>
      {/if}
    </div>
  {/if}
</div>

{#if chat.question}
  <div class="choices" in:fly={rise(8)} role="group" aria-label="Answers">
    {#each chat.question.options as option, i (i)}
      <button class={{ primary: i === 0 }} onclick={() => app.act(() => chat.reply(option))}>{option}</button>
    {/each}
    <button class="ghost" onclick={() => app.act(() => chat.stop())}>Cancel</button>
  </div>
{:else if over}
  <div class="choices" in:fly={rise(8)}>
    <button onclick={clear}><Icon name="check" size={17} /> Done</button>
    <button class="ghost" onclick={() => app.act(() => continueAsChat(chat.id!))}>
      <Icon name="chat" size={17} /> Continue as a chat
    </button>
  </div>
{/if}
<Composer
  bind:this={composer}
  {draft}
  running={chat.busy && !chat.question}
  send={() => app.act(send)}
  stop={() => chat.stop()}
  placeholder={chat.question ? "Or type your answer" : "Ask for one thing"}
  files={false}
/>

<style>
  header {
    display: flex;
    justify-content: flex-end;
    min-height: 3.6rem;
    padding: 0.5rem 1rem;
  }
  header button,
  .choices button {
    display: flex;
    align-items: center;
    gap: 0.4rem;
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
  .start {
    overflow-y: auto;
    display: grid;
    align-content: safe center;
    justify-items: center;
    gap: 1.2rem;
    padding: 1rem 1.25rem;
    text-align: center;
  }
  h2,
  .start p {
    margin: 0;
  }
  h2 {
    font-size: clamp(1.7rem, 5vw, 2.6rem);
    letter-spacing: -0.02em;
  }
  section {
    display: grid;
    gap: 0.8rem;
    width: min(34rem, 100%);
    margin-top: 0.6rem;
  }
  .choices {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    width: min(48rem, 100% - 2.5rem);
    margin: 0.4rem auto 0.8rem;
  }
  .choices button {
    border-radius: 99px;
  }
</style>
