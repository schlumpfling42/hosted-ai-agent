<script lang="ts">
  import { app } from "./app.svelte.ts";
  import Icon from "./Icon.svelte";

  let { text, label = "Copy" }: { text: string; label?: string } = $props();
  let copied = $state(false);

  async function copy() {
    // Browsers offer the clipboard only over https and on localhost.
    if (!navigator.clipboard) throw new Error("Copying needs an https address");
    await navigator.clipboard.writeText(text);
    copied = true;
    setTimeout(() => (copied = false), 1600);
  }
</script>

<button class={["ghost", { copied }]} onclick={() => app.act(copy)} aria-label={label}>
  <Icon name={copied ? "check" : "copy"} size={15} />
  <span aria-live="polite">{copied ? "Copied" : "Copy"}</span>
</button>

<style>
  button {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    min-height: 1.8rem;
    padding: 0 0.5rem;
    font-size: 0.8rem;
    color: var(--muted);
  }
  .copied {
    color: var(--accent);
  }
</style>
