<script lang="ts">
  import { app } from "./app.svelte.ts";

  type Props = {
    draft: ReturnType<typeof app.draft>;
    running: boolean;
    send: () => Promise<void>;
    stop: () => unknown;
  };
  let { draft, running, send, stop }: Props = $props();
  let picker: HTMLInputElement;
  let sending = $state(false);

  async function submit() {
    if (running || sending || (!draft.text.trim() && !draft.files.length)) return;
    sending = true;
    await app.act(send);
    sending = false;
  }

  function onkeydown(event: KeyboardEvent) {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    submit();
  }

  function onpaste(event: ClipboardEvent) {
    if (!event.clipboardData?.files.length) return;
    event.preventDefault();
    draft.upload(event.clipboardData.files);
  }

  function onpick() {
    const files = [...(picker.files ?? [])];
    picker.value = "";
    draft.upload(files);
  }
</script>

<form
  onsubmit={(event) => {
    event.preventDefault();
    submit();
  }}
>
  {#if draft.files.length}
    <ul>
      {#each draft.files as file (file.key)}
        <li>
          <button type="button" aria-label="Remove {file.name}" onclick={() => draft.remove(file.key)}>
            {file.name}
            {file.id ? "✕" : "…"}
          </button>
        </li>
      {/each}
    </ul>
  {/if}
  <div class="row">
    <button type="button" onclick={() => picker.click()}>Attach</button>
    <input type="file" multiple hidden bind:this={picker} onchange={onpick} />
    <textarea
      rows="1"
      placeholder="Message the agent"
      aria-label="Message"
      bind:value={draft.text}
      {onkeydown}
      {onpaste}></textarea>
    {#if running}
      <button type="button" onclick={() => app.act(stop)}>Stop</button>
    {:else}
      <button class="primary" disabled={sending}>Send</button>
    {/if}
  </div>
</form>

<style>
  form {
    padding: 0.75rem 1rem;
    border-top: 1px solid var(--line);
  }
  ul,
  .row {
    display: flex;
    gap: 0.5rem;
    max-width: 46rem;
    margin: 0 auto;
  }
  ul {
    flex-wrap: wrap;
    list-style: none;
    padding: 0 0 0.5rem;
  }
  .row {
    align-items: end;
  }
  textarea {
    flex: 1;
    min-width: 0;
    min-height: 2.4rem;
    max-height: 40dvh;
    padding: 0.45rem 0.7rem;
    resize: none;
    field-sizing: content;
  }
</style>
