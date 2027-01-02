<script lang="ts">
  import { fade, fly } from "svelte/transition";
  import ActivityLine from "./ActivityLine.svelte";
  import AnswerText from "./AnswerText.svelte";
  import { app } from "./app.svelte.ts";
  import Ask from "./Ask.svelte";
  import { at } from "./at.ts";
  import type { Chat } from "./chat.svelte.ts";
  import CopyButton from "./CopyButton.svelte";
  import { downloadUrl, isImage } from "./format.ts";
  import Icon from "./Icon.svelte";
  import { isNote } from "./notes.ts";
  import { quick, rise } from "./motion.ts";
  import Thought from "./Thought.svelte";
  import ToolCall from "./ToolCall.svelte";

  let { chat }: { chat: Chat } = $props();
  let box: HTMLElement;
  let stuck = $state(true);

  /** Keeps the newest text in view, unless someone has scrolled up to read. */
  function stickToBottom(node: HTMLElement) {
    let top = 0;
    const onscroll = () => {
      const atEnd = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
      // Only scrolling up lets go. Text that grows also moves the end away.
      if (atEnd) stuck = true;
      else if (node.scrollTop < top) stuck = false;
      top = node.scrollTop;
    };
    const observer = new ResizeObserver(() => {
      if (stuck) node.scrollTop = node.scrollHeight;
    });
    node.addEventListener("scroll", onscroll);
    observer.observe(node);
    observer.observe(node.firstElementChild!);
    return () => {
      node.removeEventListener("scroll", onscroll);
      observer.disconnect();
    };
  }

  function toEnd() {
    stuck = true;
    box.scrollTo({ top: box.scrollHeight, behavior: "smooth" });
  }

  // Your own message always comes into view.
  $effect(() => {
    if (chat.activity?.label === "Sending") stuck = true;
  });

  const last = $derived(chat.items.length - 1);
</script>

<div class="messages" bind:this={box} {@attach stickToBottom}>
  <div class="column">
    {#each chat.items as item, i (i)}
      <div class={["item", item.kind]} in:fly={rise(item.kind === "user" ? 24 : 10)}>
        {#if item.kind === "user"}
          <div class="bubble">
            {#each item.blocks as block, j (j)}
              {#if block.type === "file" && isImage(block.mime)}
                <img src={downloadUrl(block.file_id)} alt={block.name} />
              {:else if block.type === "file" && isNote(block.name)}
                <a class="attached" href={at(`/note/${block.file_id}`)}>
                  <Icon name="list" size={16} />
                  {block.name}
                </a>
              {:else if block.type === "file"}
                <div class="attached"><Icon name="file" size={16} /> {block.name}</div>
              {:else if block.type === "text"}
                <div class="text">{block.text}</div>
              {/if}
            {/each}
          </div>
        {:else if item.kind === "answer"}
          {const writing = $derived(i === last && chat.activity?.mood === "writing")}
          <AnswerText {chat} answer={item} {writing} />
          {#if !writing}<div class="tools"><CopyButton text={item.text} label="Copy answer" /></div>{/if}
        {:else if item.kind === "thought"}
          <Thought
            text={item.text}
            from={item.from}
            to={item.to}
            live={i === last && chat.busy && !item.to}
          />
        {:else if item.kind === "call"}
          {#if item.approval}
            {const approval = $derived(item.approval)}
            <Ask call={item.call} {approval} answer={(decision) => chat.answer(approval, decision)} />
          {:else}
            <ToolCall
              call={item.call}
              result={item.result}
              from={item.from}
              to={item.to}
              stopped={item.stopped}
            />
          {/if}
        {:else if item.kind === "notice"}
          {const signIn = $derived(item.signIn)}
          <span class="hint">{item.text}</span>
          {#if signIn}<button onclick={() => app.act(() => app.startSignIn(signIn))}>Sign in</button>{/if}
        {:else}
          <div role="alert">{item.text}</div>
        {/if}
      </div>
    {/each}
    <ActivityLine {chat} />
  </div>
</div>

{#if !stuck}
  <button class="to-end" onclick={toEnd} transition:fade={quick()} aria-label="Go to the newest message">
    <Icon name="down" size={18} />
    {#if chat.busy}New text{/if}
  </button>
{/if}

<style>
  .messages {
    height: 100%;
    overflow-y: auto;
    padding: 1.5rem 1.25rem 1rem;
    scrollbar-gutter: stable both-edges;
  }
  .column {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 0.9rem;
    max-width: 46rem;
    margin: 0 auto;
  }
  .user {
    display: grid;
    justify-items: end;
  }
  .user:not(:first-child) {
    margin-top: 1.2rem;
  }
  .bubble {
    display: grid;
    gap: 0.4rem;
    max-width: 85%;
    padding: 0.7rem 1.05rem;
    border-radius: 20px 20px 5px 20px;
    background: var(--bubble);
  }
  .bubble img {
    max-width: 100%;
    max-height: 16rem;
    border-radius: 12px;
  }
  .attached {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    font-size: 0.9rem;
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .tools {
    height: 1.8rem;
    margin-left: -0.5rem;
    opacity: 0;
    transition: opacity 0.15s;
  }
  .answer:hover .tools,
  .tools:focus-within {
    opacity: 1;
  }
  @media (hover: none) {
    .tools {
      opacity: 1;
    }
  }
  .item.error {
    padding: 0.7rem 1rem;
    border-radius: 12px;
    background: color-mix(in srgb, var(--bad) 12%, transparent);
  }
  .to-end {
    position: absolute;
    bottom: 0.8rem;
    left: 50%;
    translate: -50%;
    display: flex;
    align-items: center;
    gap: 0.4rem;
    border-radius: 99px;
    box-shadow: var(--shadow);
  }
</style>
