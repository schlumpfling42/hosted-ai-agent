<script lang="ts">
  import QuickPanel from "#lib/QuickPanel.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
</script>

<QuickPanel running={data.running || undefined} />
