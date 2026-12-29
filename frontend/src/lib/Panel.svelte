<script lang="ts">
  import type { Snippet } from "svelte";

  let { title, children }: { title: string; children: Snippet } = $props();
</script>

<svelte:head><title>{title}</title></svelte:head>

<div class="scroll">
  <section>
    <h1>{title}</h1>
    {@render children()}
  </section>
</div>

<style>
  .scroll {
    flex: 1;
    overflow-y: auto;
    padding: 1.25rem 1rem;
  }
  section {
    max-width: 46rem;
    margin: 0 auto;
  }
  h1 {
    margin: 0 0 0.5rem;
    font-size: 1.3rem;
  }
  section :global(ul) {
    list-style: none;
    margin: 0;
    padding: 0;
  }
</style>
