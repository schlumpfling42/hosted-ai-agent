<!-- What came of a quick prompt or of one run of a scheduled task, or the run itself while it is still going. -->
<script lang="ts">
  import { goto } from "$app/navigation";
  import ActivityLine from "./ActivityLine.svelte";
  import AnswerText from "./AnswerText.svelte";
  import { api, type Conversation, type QuickEntry } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import Ask from "./Ask.svelte";
  import { at } from "./at.ts";
  import { onScreen, type Answer, type Chat } from "./chat.svelte.ts";
  import CopyButton from "./CopyButton.svelte";
  import { when } from "./format.ts";
  import Icon from "./Icon.svelte";
  import { sent } from "./photo.ts";
  import { continueAsChat } from "./quick.ts";
  import ToolCall from "./ToolCall.svelte";

  type Props = {
    chat: Chat;
    result: Conversation;
    /** The list that it is in, which knows how it ended, if it ended while this page was open. */
    list: QuickEntry[];
    back: { path: string; label: string };
  };
  let { chat, result, list, back }: Props = $props();

  const entry = $derived(list.find((r) => r.id === result.id) ?? result);
  const calls = $derived(chat.items.filter((i) => i.kind === "call"));
  const photo = $derived(sent(result));
  const answer = $derived(chat.items.findLast((i): i is Answer => i.kind === "answer"));

  $effect(() => {
    const shown = chat;
    return () => shown.close();
  });
  $effect(() => onScreen(chat));

  async function remove() {
    await api(`/api/conversations/${result.id}`, { method: "DELETE" });
    await Promise.all([app.loadSchedules(), app.loadHistory(), app.loadNews()]);
    await goto(at(back.path), { replace: true });
  }
</script>

<p class="hint">
  <a href={at(back.path)}>{back.label}</a>
  {#if result.created_at}<time datetime={result.created_at}>{when(result.created_at)}</time>{/if}
</p>

{#if photo}<img src={photo.preview} alt="What you asked about" />{/if}

{#if chat.busy}
  {#each calls as { call, approval } (call.id)}
    {#if approval}<Ask {call} {approval} answer={(decision) => chat.answer(approval, decision)} />{/if}
  {/each}
  <div class="working">
    <ActivityLine {chat} />
    <button class="ghost" onclick={() => app.act(() => chat.stop())}>Stop</button>
  </div>
{:else if entry.outcome === "error" || entry.outcome === "stopped"}
  <p class={{ error: entry.outcome === "error" }}>{entry.note}</p>
{/if}

{#if answer}
  <AnswerText {chat} {answer} />
{/if}
{#each calls as { call, result } (call.id)}
  {#if result?.files?.length}<ToolCall {call} {result} running={false} />{/if}
{/each}

{#if !chat.busy}
  <div class="actions">
    {#if chat.items.length}
      <button onclick={() => app.act(() => continueAsChat(result.id))}>
        <Icon name="chat" size={18} /> Continue as a chat
      </button>
    {/if}
    {#if answer}<CopyButton text={answer.text} label="Copy answer" />{/if}
    <button
      class="ghost icon delete"
      aria-label="Delete this result"
      title="Delete"
      onclick={() => app.act(remove)}
    >
      <Icon name="trash" size={18} />
    </button>
  </div>
{/if}
{#if calls.length}
  <details>
    <summary>What the agent did</summary>
    {#each calls as { call, result } (call.id)}<ToolCall {call} {result} running={chat.busy} />{/each}
  </details>
{/if}

<style>
  .hint {
    display: flex;
    flex-wrap: wrap;
    gap: 0 1rem;
    margin: 0 0 1rem;
  }
  img {
    display: block;
    max-width: 100%;
    max-height: 16rem;
    margin-bottom: 1rem;
    border-radius: 12px;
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
  .actions .delete {
    display: grid;
    margin-left: auto;
  }
  details {
    margin-top: 1.2rem;
  }
  summary {
    color: var(--muted);
    cursor: pointer;
  }
</style>
