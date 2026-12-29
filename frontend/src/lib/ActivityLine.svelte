<!-- The agent's face under the newest message, and what it is doing. -->
<script lang="ts">
  import { fly } from "svelte/transition";
  import Bot from "./Bot.svelte";
  import { botIn } from "./botMove.ts";
  import type { Chat } from "./chat.svelte.ts";
  import { duration } from "./format.ts";
  import { rise } from "./motion.ts";

  let { chat }: { chat: Chat } = $props();
  let now = $state(Date.now());
  const seconds = $derived(chat.activity ? (now - chat.activity.since) / 1000 : 0);

  $effect(() => {
    if (!chat.busy) return;
    now = Date.now();
    const timer = setInterval(() => (now = Date.now()), 500);
    return () => clearInterval(timer);
  });
</script>

<div class="line">
  <span in:botIn|global={{ key: "bot" }}>
    <Bot mood={chat.activity?.mood ?? (chat.finished ? "happy" : "idle")} size={34} />
  </span>
  {#if chat.activity}
    {#key chat.activity.label}
      <span class="label" role="status" in:fly={rise(8)}>{chat.activity.label}</span>
    {/key}
    {#if seconds >= 3}<span class="hint">
        {[chat.activity.detail, duration(seconds)].filter(Boolean).join(", ")}
      </span>{/if}
  {/if}
</div>

<style>
  .line {
    display: flex;
    align-items: center;
    gap: 0.7rem;
    min-height: 2.8rem;
    padding-top: 0.3rem;
  }
  .hint {
    font-variant-numeric: tabular-nums;
  }
  .label {
    font-weight: 600;
    overflow-wrap: anywhere;
    color: transparent;
    background: linear-gradient(100deg, var(--muted) 35%, var(--accent) 50%, var(--muted) 65%) 0 0 / 300% 100%;
    background-clip: text;
    animation: shimmer 2.2s linear infinite;
  }
  @keyframes shimmer {
    from {
      background-position: 100% 0;
    }
    to {
      background-position: 0 0;
    }
  }
</style>
