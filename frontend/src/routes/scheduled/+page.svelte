<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { app } from "#lib/app.svelte.ts";
  import { at } from "#lib/at.ts";
  import Icon from "#lib/Icon.svelte";
  import { quick, shuffle } from "#lib/motion.ts";
  import Panel from "#lib/Panel.svelte";
  import Task from "#lib/Task.svelte";
</script>

<Panel title="Scheduled">
  <ul>
    {#each app.schedules as task (task.id)}
      <li transition:slide={quick()} animate:flip={shuffle()}><Task {task} /></li>
    {/each}
  </ul>
  <div class="ask">
    <p class="hint">
      To schedule something, ask for it in a quick prompt or a chat. For example: “Look for news about solar
      power every Friday at 5 pm, and sum up the three most important ones.”
    </p>
    <a class="button primary" href={at("/quick")}><Icon name="bolt" /> Quick prompt</a>
  </div>
</Panel>

<style>
  .ask {
    display: grid;
    justify-items: start;
    gap: 0.8rem;
    margin-top: 1rem;
  }
  p {
    margin: 0;
  }
  a {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    font-weight: 600;
  }
</style>
