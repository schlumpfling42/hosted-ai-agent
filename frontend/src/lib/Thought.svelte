<script lang="ts">
  import { slide } from "svelte/transition";
  import { duration } from "./format.ts";
  import Icon from "./Icon.svelte";
  import { quick } from "./motion.ts";

  type Props = { text: string; from?: number; to?: number; live: boolean };
  let { text, from, to, live }: Props = $props();
  let open = $state(false);
  const seconds = $derived(from && to ? to - from : 0);

  /** Shows the newest lines while the agent is still thinking. */
  function tail(box: HTMLElement) {
    $effect(() => {
      void text;
      box.scrollTop = box.scrollHeight;
    });
  }
</script>

{#if live}
  <div class="live" {@attach tail} out:slide={quick()}>{text}</div>
{:else}
  <div>
    <button class="ghost line" aria-expanded={open} onclick={() => (open = !open)}>
      <Icon name="chevron" size={15} />
      {seconds >= 1 ? `Thought for ${duration(seconds)}` : "Thought it over"}
    </button>
    {#if open}<div class="full" transition:slide={quick()}>{text}</div>{/if}
  </div>
{/if}

<style>
  .live,
  .full {
    color: var(--muted);
    font-size: 0.9rem;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    border-left: 2px solid var(--line);
    padding-left: 0.9rem;
  }
  .live {
    max-height: 6.2rem;
    overflow: hidden;
    mask-image: linear-gradient(transparent, #000 60%);
  }
  .full {
    margin: 0.3rem 0 0 0.4rem;
  }
</style>
