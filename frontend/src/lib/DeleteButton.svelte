<!-- A trash can. If files go too, it asks once more, because lists that someone keeps can be among them. -->
<script lang="ts">
  import { app } from "./app.svelte.ts";
  import Icon from "./Icon.svelte";

  type Props = { label: string; files?: number; remove: () => unknown };
  let { label, files = 0, remove }: Props = $props();
  let confirming = $state(false);

  function press() {
    if (files && !confirming) {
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
    {files === 1 ? "Delete with its file?" : `Delete with its ${files} files?`}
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
