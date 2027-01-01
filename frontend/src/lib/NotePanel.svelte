<!-- A note or a checklist: tick things off, add to it, or edit all of it. Every change is saved at once. -->
<script lang="ts">
  import { untrack } from "svelte";
  import { api, ApiError, type Note } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { downloadUrl } from "./format.ts";
  import Icon from "./Icon.svelte";
  import Markdown from "./Markdown.svelte";
  import { addItem, change, labels, setTick } from "./notes.ts";
  import Sheet from "./Sheet.svelte";

  let { opened }: { opened: Note } = $props();
  /** The newest version that the server has told. */
  let note = $state.raw(untrack(() => opened));
  /** What is on the screen, which is ahead of the server while a change is being saved. */
  let text = $state(untrack(() => opened.text));
  let editing = $state<string | null>(null);
  let added = $state("");
  let saving = $state(0);
  let queue: Promise<unknown> = Promise.resolve();

  const path = $derived(`/api/notes/${note.id}`);
  const items = $derived(labels(text));
  const done = $derived(items.filter((i) => i.ticked).length);
  // The panel already has the heading.
  const body = $derived.by(() => {
    const [first, ...rest] = text.split("\n");
    return /^#\s/.test(first) ? rest.join("\n") : text;
  });

  function show(newest: Note) {
    note = newest;
    text = newest.text;
  }

  /** Shows a change at once, and saves one after the other. */
  function apply(edit: (text: string) => string | null) {
    text = edit(text) ?? text;
    saving++;
    queue = queue.then(async () => {
      try {
        note = await change(note, edit);
      } catch (error) {
        app.fail(error);
      } finally {
        if (--saving === 0) {
          text = note.text;
          app.loadNotes().catch(() => {});
        }
      }
    });
  }

  function tick(index: number, ticked: boolean) {
    const { label } = items[index];
    apply((text) => setTick(text, index, label, ticked));
  }

  function add(event: SubmitEvent) {
    event.preventDefault();
    const item = added.trim();
    added = "";
    if (item) apply((text) => addItem(text, item));
  }

  async function save() {
    await queue;
    try {
      show(await api<Note>(path, { method: "PUT", body: { text: editing, version: note.version } }));
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 409)) throw error;
      // Keep what was typed, and let the next press overwrite the other change knowingly.
      note = await api<Note>(path);
      throw new Error("This note was changed somewhere else. Press Save again to keep your version.", {
        cause: error,
      });
    }
    editing = null;
    await app.loadNotes();
  }

  // The agent or another device may change it while it is open.
  const newest = $derived(app.notes.find((n) => n.id === note.id)?.version);
  $effect(() => {
    if (!newest || untrack(() => newest === note.version || saving || editing !== null)) return;
    api<Note>(path)
      .then((found) => {
        if (!saving && editing === null) show(found);
      })
      .catch(() => {});
  });
</script>

<Sheet icon={items.length ? "list" : "text"} title={note.title}>
  {#snippet buttons()}
    {#if editing === null}
      {#if items.length}<span class="count">{done} of {items.length}</span>{/if}
      <button class="ghost icon" aria-label="Edit" title="Edit" onclick={() => (editing = text)}>
        <Icon name="pencil" />
      </button>
      <a
        class="button ghost icon"
        href={downloadUrl(note.id)}
        download={note.name}
        aria-label="Download"
        title="Download"
      >
        <Icon name="download" />
      </a>
    {/if}
  {/snippet}

  {#if editing !== null}
    <form
      class="edit"
      onsubmit={(event) => {
        event.preventDefault();
        app.act(save);
      }}
    >
      <textarea aria-label="Text of the note" bind:value={editing} {@attach (node) => node.focus()}
      ></textarea>
      <p class="hint">“- [ ] ” at the start of a line makes a box to tick, and “# ” a heading.</p>
      <div>
        <button type="button" class="ghost" onclick={() => (editing = null)}>Cancel</button>
        <button class="primary">Save</button>
      </div>
    </form>
  {:else}
    <div class="text">
      {#if body.trim()}<Markdown source={body} {tick} />{:else}<p class="hint">Nothing here yet.</p>{/if}
    </div>
    {#if items.length}
      <form class="add" onsubmit={add}>
        <input
          aria-label="Add to the list"
          placeholder="Add to the list"
          maxlength="500"
          bind:value={added}
        />
        <button class="ghost icon" aria-label="Add" disabled={!added.trim()}><Icon name="plus" /></button>
      </form>
    {/if}
  {/if}
</Sheet>

<style>
  .count {
    flex: none;
    font-size: 0.9rem;
    font-variant-numeric: tabular-nums;
  }
  .text {
    min-height: 0;
    overflow-y: auto;
    padding: 0.2rem 1.25rem 1.25rem;
  }
  .text p {
    margin: 0;
  }
  .add,
  .edit {
    padding: 0.7rem 1.25rem max(0.9rem, env(safe-area-inset-bottom));
  }
  .add {
    display: flex;
    gap: 0.4rem;
    border-top: 1px solid var(--line);
  }
  .add input {
    flex: 1;
    min-width: 0;
    padding: 0.45rem 0.9rem;
  }
  .edit {
    display: grid;
    gap: 0.7rem;
    min-height: 0;
    overflow-y: auto;
  }
  textarea {
    width: 100%;
    height: 50dvh;
    padding: 0.8rem 0.9rem;
    line-height: 1.5;
    resize: none;
  }
  .edit p {
    margin: 0;
  }
  .edit div {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
  }
</style>
