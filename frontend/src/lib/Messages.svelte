<script lang="ts">
  import { app } from "./app.svelte.ts";
  import type { Chat } from "./chat.svelte.ts";
  import Markdown from "./Markdown.svelte";
  import ToolCall from "./ToolCall.svelte";

  let { chat }: { chat: Chat } = $props();

  /** Keeps the newest text in view, unless someone has scrolled up to read. */
  function stickToBottom(box: HTMLElement) {
    let stuck = true;
    const onscroll = () => (stuck = box.scrollHeight - box.scrollTop - box.clientHeight < 80);
    const observer = new ResizeObserver(() => {
      if (stuck) box.scrollTop = box.scrollHeight;
    });
    box.addEventListener("scroll", onscroll);
    observer.observe(box);
    observer.observe(box.firstElementChild!);
    return () => {
      box.removeEventListener("scroll", onscroll);
      observer.disconnect();
    };
  }
</script>

<div class="messages" {@attach stickToBottom}>
  <div class="column">
    {#each chat.items as item, i (i)}
      {#if item.kind === "user"}
        <div class="user">
          {#each item.blocks as block, j (j)}
            {#if block.type === "file"}<div class="hint">📎 {block.name}</div>{/if}
            {#if block.type === "text"}<div class="text">{block.text}</div>{/if}
          {/each}
        </div>
      {:else if item.kind === "answer"}
        <Markdown source={item.text} />
      {:else if item.kind === "call"}
        <ToolCall call={item.call} result={item.result} />
      {:else if item.kind === "notice"}
        {const signIn = $derived(item.signIn)}
        <div class="hint">
          {item.text}
          {#if signIn}<button onclick={() => app.act(() => app.startSignIn(signIn))}>Sign in</button>{/if}
        </div>
      {:else}
        <div class="error" role="alert">{item.text}</div>
      {/if}
    {/each}
    {#if chat.thinking}<div class="hint" role="status">Thinking…</div>{/if}
  </div>
</div>

<style>
  .messages {
    flex: 1;
    overflow-y: auto;
    padding: 1.25rem 1rem;
  }
  .column {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 1rem;
    max-width: 46rem;
    margin: 0 auto;
  }
  .user {
    padding: 0.6rem 0.9rem;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 10px;
  }
  .text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
</style>
