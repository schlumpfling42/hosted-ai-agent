<!-- One entry in the lists of files, connectors and sign-ins. -->
<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = { title: string; hint: string; before?: Snippet; children?: Snippet };
  let { title, hint, before, children }: Props = $props();
</script>

<li>
  {@render before?.()}
  <div>
    {title}
    <div class="hint">{hint}</div>
  </div>
  {@render children?.()}
</li>

<style>
  li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem;
    padding: 0.6rem 0;
    border-bottom: 1px solid var(--line);
  }
  li > div {
    flex: 1;
    min-width: 10rem;
    overflow-wrap: anywhere;
  }
</style>
