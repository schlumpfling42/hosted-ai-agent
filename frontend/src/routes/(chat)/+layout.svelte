<!--
  Both pages here only name a chat, and this layout draws it. So when a new chat gets its own address with its first
  message, everything stays on screen and keeps moving.
-->
<script lang="ts">
  import { page } from "$app/state";
  import ChatView from "#lib/ChatView.svelte";

  let { children } = $props();
</script>

{@render children()}
{#if page.data.chat}<ChatView chat={page.data.chat} />{/if}
