<!-- An answer of the agent. Once it is complete, people can tick the boxes in it. -->
<script lang="ts">
  import type { Answer, Chat } from "./chat.svelte.ts";
  import Markdown from "./Markdown.svelte";
  import { labels } from "./notes.ts";

  let { chat, answer, writing = false }: { chat: Chat; answer: Answer; writing?: boolean } = $props();

  function tick(index: number, ticked: boolean) {
    chat.tick(answer, labels(answer.text)[index].label, index, ticked);
  }
</script>

<Markdown source={answer.text} {writing} tick={chat.busy ? undefined : tick} />
