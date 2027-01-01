<script lang="ts">
  import NotePanel from "#lib/NotePanel.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
</script>

{#if data.note}{#key data.note.id}<NotePanel opened={data.note} />{/key}{/if}
