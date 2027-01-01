<script lang="ts">
  import type { Snippet } from "svelte";

  let { title, children }: { title: string; children: Snippet } = $props();
</script>

<svelte:head><title>{title}</title></svelte:head>

<header><h1>{title}</h1></header>
<div class="scroll">
  <section>{@render children()}</section>
</div>

<style>
  header {
    display: flex;
    align-items: center;
    min-height: 4.2rem;
    padding: 0 1.25rem;
  }
  h1 {
    width: 100%;
  }
  h1,
  section {
    max-width: 48rem;
    margin: 0 auto;
  }
  h1 {
    font-size: 1.9rem;
    line-height: 1.2;
    letter-spacing: -0.02em;
  }
  .scroll {
    flex: 1;
    overflow-y: auto;
    padding: 0.4rem 1.25rem 2rem;
  }
  section :global(ul) {
    display: grid;
    gap: 0.6rem;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  @media (max-width: 760px) {
    header {
      min-height: 3.6rem;
    }
    h1 {
      font-size: 1.4rem;
    }
  }
</style>
