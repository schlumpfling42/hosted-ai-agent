<!-- A new chat, before its first message. -->
<script lang="ts">
  import { fade, fly } from "svelte/transition";
  import Bot from "./Bot.svelte";
  import { botOut } from "./botMove.ts";
  import Icon, { type IconName } from "./Icon.svelte";
  import { quick, rise } from "./motion.ts";

  let { typing, pick }: { typing: boolean; pick: (text: string) => void } = $props();

  const IDEAS: { icon: IconName; title: string; text: string }[] = [
    { icon: "text", title: "Sum up a file", text: "Sum up the attached file in five points." },
    { icon: "file", title: "Write a Word report", text: "Create a Word report about " },
    { icon: "table", title: "Build a spreadsheet", text: "Create an Excel budget for " },
    { icon: "slides", title: "Make a slide deck", text: "Create a PowerPoint with five slides about " },
  ];
</script>

<div class="welcome" out:fade={quick()}>
  <span class="bot" out:botOut|global={{ key: "bot" }}>
    <Bot size={104} follow mood={typing ? "writing" : "idle"} />
  </span>
  <h2>What are we working on?</h2>
  <ul>
    {#each IDEAS as { icon, title, text }, i (title)}
      <li in:fly|global={{ ...rise(16), delay: 60 * i }}>
        <button onclick={() => pick(text)}>
          <Icon name={icon} />
          {title}
        </button>
      </li>
    {/each}
  </ul>
</div>

<style>
  .welcome {
    height: 100%;
    overflow-y: auto;
    display: grid;
    align-content: center;
    justify-items: center;
    gap: 1.4rem;
    padding: 1.5rem 1.25rem;
    text-align: center;
  }
  h2 {
    margin: 0;
    font-size: clamp(1.7rem, 5vw, 2.6rem);
    letter-spacing: -0.02em;
  }
  ul {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 0.6rem;
    max-width: 40rem;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  button {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    padding: 0.55rem 1rem;
    border-radius: 99px;
  }
  button :global(svg) {
    color: var(--accent);
  }
</style>
