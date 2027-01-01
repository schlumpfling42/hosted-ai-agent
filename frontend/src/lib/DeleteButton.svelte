<!-- A trash can. If files go too, it asks once more, because lists that someone keeps can be among them. `question` makes
     it ask in any case. -->
<script lang="ts">
  import { app } from "./app.svelte.ts";
  import Icon from "./Icon.svelte";

  type Props = { label: string; files?: number; question?: string; remove: () => unknown };
  let { label, files = 0, question = "", remove }: Props = $props();
  let confirming = $state(false);
  const ask = $derived(
    files > 1 ? `Delete with its ${files} files?` : files ? "Delete with its file?" : question,
  );

  function press() {
    if (ask && !confirming) {
      confirming = true;
      setTimeout(() => (confirming = false), 4000);
    } else app.act(remove);
  }
</script>

<button
  class={["ghost", { confirming, icon: !confirming }]}
  aria-label={confirming ? undefined : label}
  title={confirming ? undefined : "Delete"}
  onclick={press}
>
  {#if confirming}
    {ask}
  {:else}
    <Icon name="trash" size={18} />
  {/if}
</button>

<style>
  button {
    flex: none;
    color: var(--muted);
  }
  .confirming {
    color: var(--bad);
  }
</style>
