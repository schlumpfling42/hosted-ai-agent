<!-- Keeps the start page on screen behind a quick prompt. -->
<script lang="ts">
  import Home from "#lib/Home.svelte";

  let { children } = $props();
</script>

<Home />
{@render children()}
