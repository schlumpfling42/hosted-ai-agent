<script lang="ts">
  import ChatView from "#lib/ChatView.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
</script>

{#if data.conversation}
  {#key data.conversation.id}
    <ChatView conversation={data.conversation} />
  {/key}
{/if}
