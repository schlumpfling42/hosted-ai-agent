<script lang="ts">
  import { flip } from "svelte/animate";
  import { onDestroy, tick } from "svelte";
  import { scale } from "svelte/transition";
  import type { Config } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import Icon from "./Icon.svelte";
  import { quick, shuffle } from "./motion.ts";
  import { canRecord, Voice } from "./voice.svelte.ts";

  type Props = {
    draft: ReturnType<typeof app.draft>;
    running: boolean;
    send: () => void;
    stop: () => unknown;
    setModel?: () => unknown;
    placeholder?: string;
    /** Whether it takes files too. */
    files?: boolean;
    models?: Config["models"];
  };
  let {
    draft,
    running,
    send,
    stop,
    setModel = () => {},
    placeholder = "Message the agent",
    files = true,
    models = app.config?.models ?? [],
  }: Props = $props();
  const voice = new Voice();
  const HINTS = {
    starting: "Turning on the microphone",
    listening: "Listening. Pause when you're done.",
    writing: "Writing down what you said",
  };
  const hint = $derived(
    voice.state === "off"
      ? ""
      : voice.state === "listening" && voice.again
        ? "Please say that again."
        : HINTS[voice.state],
  );
  let picker: HTMLInputElement;
  let area: HTMLTextAreaElement;

  const uploading = $derived(draft.files.some((f) => !f.id));
  const ready = $derived(!uploading && (draft.text.trim() !== "" || draft.files.length > 0));

  export function focus() {
    area.focus();
    area.setSelectionRange(area.value.length, area.value.length);
  }

  function submit() {
    if (voice.state !== "off") {
      // The last words are still on their way.
      sendAfter = true;
      voice.finish();
    } else if (!running && ready) send();
  }

  function onkeydown(event: KeyboardEvent) {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    submit();
  }

  function onpaste(event: ClipboardEvent) {
    if (!files || !event.clipboardData?.files.length) return;
    event.preventDefault();
    draft.upload(event.clipboardData.files);
  }

  /** Someone pressed Send while they were still speaking. */
  let sendAfter = false;
  /** The box shows what is being said, so nobody can type there. */
  let live = $state(false);
  onDestroy(() => voice.cancel());

  /**
   * Sends what was said. If something was already in the box, or if people want to check it first, it only adds to the
   * box, so that nothing goes out early.
   */
  async function speak() {
    const target = draft;
    const before = target.text;
    const add = (text: string, to: string) => `${to.trimEnd()} ${text}`.trimStart();
    const show = async (text: string) => {
      target.text = add(text, before);
      await tick();
      area.scrollTop = area.scrollHeight;
    };
    sendAfter = false;
    live = app.liveText;
    const checking = live;
    let text: string;
    try {
      text = await voice.listen(
        checking ? show : undefined,
        app.phoneSpeech ? { language: app.config?.voice_language ?? "" } : undefined,
      );
    } finally {
      live = false;
    }
    if (!text) {
      if (checking) target.text = before; // Cancelled.
      return;
    }
    const alone = !checking && !target.text.trim() && !target.files.length;
    target.text = add(text, checking ? before : target.text);
    if (target !== draft) return;
    if (alone || sendAfter) submit();
    else if (checking) {
      await tick();
      focus();
    }
  }

  function onpick() {
    const picked = [...(picker.files ?? [])];
    picker.value = "";
    draft.upload(picked);
  }
</script>

<form
  onsubmit={(event) => {
    event.preventDefault();
    submit();
  }}
>
  <div class={["card", { running }]}>
    {#if draft.files.length}
      <ul>
        {#each draft.files as file (file.key)}
          <li transition:scale={quick()} animate:flip={shuffle()}>
            {#if file.preview}<img src={file.preview} alt="" />{:else}<Icon name="file" />{/if}
            <span>{file.name}</span>
            <button
              type="button"
              class="ghost icon"
              aria-label="Remove {file.name}"
              onclick={() => draft.remove(file.key)}
            >
              <Icon name="close" size={15} />
            </button>
            {#if !file.id}<progress value={file.progress} aria-label="Upload of {file.name}"></progress>{/if}
          </li>
        {/each}
      </ul>
    {/if}
    <textarea
      rows="1"
      placeholder={hint || placeholder}
      aria-label="Message"
      bind:this={area}
      bind:value={draft.text}
      readonly={live}
      onpointerdown={() => live && voice.finish()}
      {onkeydown}
      {onpaste}></textarea>
    <div class="row">
      {#if files}
        <button type="button" class="ghost icon" aria-label="Attach files" onclick={() => picker.click()}>
          <Icon name="clip" />
        </button>
      {/if}
      <input type="file" multiple hidden bind:this={picker} onchange={onpick} />
      {#if models.length > 1}
        <select class="ghost" aria-label="Model" bind:value={draft.model} onchange={() => app.act(setModel)}>
          {#each models as model (model.id)}<option value={model.id}>{model.label}</option>{/each}
        </select>
      {:else}
        <span class="hint">{models[0]?.label}</span>
      {/if}
      {#if voice.state !== "off"}
        <button type="button" class="ghost" onclick={() => voice.cancel()}>Cancel</button>
      {/if}
      {#if app.config?.voice && canRecord && (!running || voice.state !== "off")}
        <button
          type="button"
          class={["ghost icon mic", voice.state]}
          style:--level={voice.level}
          aria-label={voice.state === "listening" ? "Done speaking" : "Speak"}
          disabled={voice.state === "starting" || voice.state === "writing"}
          onclick={() => (voice.state === "listening" ? voice.finish() : app.act(speak))}
        >
          <Icon name="mic" />
        </button>
      {/if}
      <span class="spoken" role="status">{hint}</span>
      {#if running}
        <button type="button" class="go stop" aria-label="Stop" onclick={() => app.act(stop)}><i></i></button>
      {:else}
        <button class="go" aria-label="Send" disabled={!ready || voice.state === "starting"}>
          <Icon name="up" />
        </button>
      {/if}
    </div>
  </div>
</form>

<style>
  form {
    padding: 0 1.25rem max(1rem, env(safe-area-inset-bottom));
  }
  .card {
    max-width: 48rem;
    margin: 0 auto;
    padding: 0.6rem;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 22px;
    box-shadow: var(--shadow);
    transition:
      border-color 0.2s,
      box-shadow 0.2s;
  }
  .card:focus-within {
    border-color: var(--accent);
    box-shadow:
      var(--shadow),
      0 0 0 4px color-mix(in srgb, var(--accent) 14%, transparent);
  }
  textarea {
    display: block;
    width: 100%;
    max-height: 40dvh;
    padding: 0.35rem 0.6rem 0.6rem;
    border: 0;
    outline: none;
    background: none;
    resize: none;
    field-sizing: content;
  }
  /* Writing and dictation tools on a computer draw a button on the top of the text cursor. Give it room. */
  @media (hover: hover) and (pointer: fine) {
    textarea {
      padding-top: 1.1rem;
    }
    textarea::placeholder {
      text-indent: 2px;
    }
  }
  .row {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .row .hint,
  select {
    margin-right: auto;
    min-width: 0;
    font-size: 0.9rem;
    text-overflow: ellipsis;
  }
  option {
    background: var(--surface);
  }
  .mic {
    border-radius: 50%;
  }
  .mic.listening {
    color: var(--on-accent);
    background: var(--warm);
    box-shadow: 0 0 0 calc(var(--level) * 12px) color-mix(in srgb, var(--warm) 30%, transparent);
    transition: box-shadow 0.08s linear;
  }
  .mic.writing,
  .mic.starting {
    animation: wait 1.2s ease-in-out infinite;
  }
  @keyframes wait {
    50% {
      opacity: 0.3;
    }
  }
  .spoken {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .go {
    display: grid;
    place-content: center;
    width: 2.5rem;
    height: 2.5rem;
    padding: 0;
    border: 0;
    border-radius: 50%;
    color: var(--on-accent);
    background: var(--accent);
    transition:
      transform 0.2s cubic-bezier(0.2, 1.8, 0.4, 1),
      background 0.2s,
      opacity 0.2s;
  }
  .go:not(:disabled):hover {
    transform: scale(1.08);
  }
  .go:disabled {
    transform: scale(0.88);
    opacity: 0.35;
  }
  .stop {
    background: var(--warm);
  }
  .stop i {
    width: 0.8rem;
    height: 0.8rem;
    border-radius: 3px;
    background: var(--on-accent);
  }
  ul {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin: 0;
    padding: 0.2rem 0.2rem 0.6rem;
    list-style: none;
  }
  li {
    position: relative;
    display: flex;
    align-items: center;
    gap: 0.5rem;
    max-width: 16rem;
    padding: 0.3rem 0.3rem 0.3rem 0.6rem;
    overflow: hidden;
    font-size: 0.9rem;
    border-radius: 11px;
    background: var(--sunken);
  }
  li span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  li img {
    width: 2rem;
    height: 2rem;
    margin-left: -0.3rem;
    border-radius: 7px;
    object-fit: cover;
  }
  li .icon {
    width: 1.8rem;
    min-height: 1.8rem;
  }
  progress {
    position: absolute;
    inset: auto 0 0;
    width: 100%;
    height: 3px;
    appearance: none;
    border: 0;
    background: none;
  }
  progress::-webkit-progress-bar {
    background: none;
  }
  progress::-webkit-progress-value {
    background: var(--accent);
    transition: width 0.2s;
  }
  progress::-moz-progress-bar {
    background: var(--accent);
  }
</style>
