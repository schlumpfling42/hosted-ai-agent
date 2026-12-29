<!-- What one entry in the lists of files, connectors and sign-ins shows. -->
<script lang="ts">
  import type { Snippet } from "svelte";

  type Props = { title: string; hint: string; before?: Snippet; children?: Snippet };
  let { title, hint, before, children }: Props = $props();
</script>

<div class="row">
  {@render before?.()}
  <div class="what">
    <strong>{title}</strong>
    <div class="hint">{hint}</div>
  </div>
  <div class="actions">{@render children?.()}</div>
</div>

<style>
  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.6rem 0.9rem;
    padding: 0.8rem 1rem;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
  }
  .what {
    flex: 1;
    min-width: 9rem;
    line-height: 1.4;
    overflow-wrap: anywhere;
  }
  strong {
    font-weight: 600;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
  }
</style>
