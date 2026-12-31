<!-- What came of one run of a scheduled task, or the run itself while it is still going. -->
<script lang="ts">
  import ActivityLine from "#lib/ActivityLine.svelte";
  import { api, type Conversation } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import Ask from "#lib/Ask.svelte";
  import { at } from "#lib/at.ts";
  import type { Chat } from "#lib/chat.svelte.ts";
  import CopyButton from "#lib/CopyButton.svelte";
  import { when } from "#lib/format.ts";
  import Icon from "#lib/Icon.svelte";
  import Markdown from "#lib/Markdown.svelte";
  import Panel from "#lib/Panel.svelte";
  import { continueAsChat } from "#lib/quick.ts";
  import ToolCall from "#lib/ToolCall.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
  const path = $derived(`/api/conversations/${data.result?.id}`);
  // The list knows how it ended, if it ended while this page was open.
  const entry = $derived(
    app.schedules.flatMap((s) => s.results).find((r) => r.id === data.result?.id) ?? data.result,
  );

  $effect(() => {
    const { chat } = data;
    return () => chat?.close();
  });

  $effect(() => {
    if (!entry?.unread || document.visibilityState !== "visible") return;
    app.act(async () => {
      await api(path, { method: "PATCH", body: { unread: false } });
      await app.loadSchedules();
    });
  });
</script>

{#snippet page(chat: Chat, result: Conversation)}
  {const calls = $derived(chat.items.filter((i) => i.kind === "call"))}
  {const answer = $derived(chat.items.findLast((i) => i.kind === "answer"))}
  <p class="hint">
    <a href={at("/scheduled")}>All scheduled tasks</a>
    {#if result.created_at}<time datetime={result.created_at}>{when(result.created_at)}</time>{/if}
  </p>

  {#if chat.busy}
    {#each calls as { call, approval } (call.id)}
      {#if approval}<Ask {call} {approval} answer={(decision) => chat.answer(approval, decision)} />{/if}
    {/each}
    <div class="working">
      <ActivityLine {chat} />
      <button class="ghost" onclick={() => app.act(() => chat.stop())}>Stop</button>
    </div>
  {:else if entry && (entry.outcome === "error" || entry.outcome === "stopped")}
    <p class={{ error: entry.outcome === "error" }}>{entry.note}</p>
  {/if}

  {#if answer}
    <Markdown source={answer.text} />
  {/if}
  {#each calls as { call, result } (call.id)}
    {#if result?.files?.length}<ToolCall {call} {result} running={false} />{/if}
  {/each}

  {#if !chat.busy && chat.items.length}
    <div class="actions">
      <button onclick={() => app.act(() => continueAsChat(result.id))}>
        <Icon name="chat" size={18} /> Continue as a chat
      </button>
      {#if answer}<CopyButton text={answer.text} label="Copy answer" />{/if}
    </div>
  {/if}
  {#if calls.length}
    <details>
      <summary>What the agent did</summary>
      {#each calls as { call, result } (call.id)}<ToolCall {call} {result} running={chat.busy} />{/each}
    </details>
  {/if}
{/snippet}

<Panel title={data.result?.title ?? ""}>
  {#if data.chat && data.result}{@render page(data.chat, data.result)}{/if}
</Panel>

<style>
  .hint {
    display: flex;
    flex-wrap: wrap;
    gap: 0 1rem;
    margin: 0 0 1rem;
  }
  .working,
  .actions {
    display: flex;
    align-items: center;
    gap: 0.6rem;
  }
  .working {
    justify-content: space-between;
  }
  .actions {
    margin-top: 1.2rem;
  }
  .actions button {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  details {
    margin-top: 1.2rem;
  }
  summary {
    color: var(--muted);
    cursor: pointer;
  }
</style>
