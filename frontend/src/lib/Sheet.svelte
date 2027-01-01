<!-- A small panel over the start page. It has its own address, so the back button closes it too. -->
<script lang="ts">
  import { onMount, type Snippet } from "svelte";
  import { afterNavigate, goto } from "$app/navigation";
  import { at } from "./at.ts";
  import Icon, { type IconName } from "./Icon.svelte";

  type Props = {
    icon: IconName;
    title: string;
    /** Shown in place of the icon and the title. */
    instead?: Snippet;
    /** More buttons next to the cross. */
    buttons?: Snippet;
    children: Snippet;
  };
  let { icon, title, instead, buttons, children }: Props = $props();
  let dialog: HTMLDialogElement;
  let cameFromApp = false;
  let pressedOutside = false;

  afterNavigate(({ from }) => (cameFromApp = from !== null));
  onMount(() => dialog.showModal());

  /** Every way to close the panel ends here or in the dialog's own closing, which does the same. */
  export const close = () => dialog.close();

  /** Goes back to where the panel was opened. */
  const leave = () => (cameFromApp ? history.back() : goto(at("/"), { replace: true }));

  const isOutside = (event: Event) => event.target === dialog;
</script>

<!-- Pressing outside counts only if it also started there, and not at the end of selecting text. -->
<dialog
  bind:this={dialog}
  aria-labelledby="sheet-title"
  onclose={leave}
  onpointerdown={(event) => (pressedOutside = isOutside(event))}
  onclick={(event) => pressedOutside && isOutside(event) && close()}
>
  <div class="panel">
    <header>
      {#if instead}
        {@render instead()}
      {:else}
        <Icon name={icon} size={18} />
      {/if}
      <h2 id="sheet-title" class={{ unseen: instead }}>{title}</h2>
      {@render buttons?.()}
      <button class="ghost icon" aria-label="Close" onclick={close}>
        <Icon name="close" />
      </button>
    </header>
    {@render children()}
  </div>
</dialog>

<style>
  dialog {
    width: min(34rem, 100vw - 2rem);
    max-width: none;
    margin: 16vh auto auto;
    padding: 0;
    color: var(--ink);
    background: var(--bg);
    border: 1px solid var(--line);
    border-radius: 26px;
    box-shadow: var(--shadow);
    animation: arrive 0.24s cubic-bezier(0.2, 0.9, 0.3, 1.1);
  }
  dialog::backdrop {
    background: rgb(0 0 0 / 0.5);
    backdrop-filter: blur(3px);
    animation: dim 0.24s;
  }
  @keyframes arrive {
    from {
      opacity: 0;
      transform: translateY(var(--from, -14px)) scale(0.98);
    }
  }
  @keyframes dim {
    from {
      opacity: 0;
    }
  }
  .panel {
    display: flex;
    flex-direction: column;
    max-height: 82dvh;
  }
  header {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.7rem 0.7rem 0.5rem 1.25rem;
    color: var(--muted);
  }
  h2 {
    flex: 1;
    min-width: 0;
    margin: 0;
    overflow: hidden;
    font: 500 0.98rem/1.4 var(--body);
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .unseen {
    opacity: 0;
  }
  /* On a phone it comes from the bottom, where the thumb is. */
  @media (max-width: 760px) {
    dialog {
      --from: 40px;
      width: 100vw;
      margin: auto 0 0;
      border-width: 1px 0 0;
      border-radius: 26px 26px 0 0;
    }
  }
</style>
