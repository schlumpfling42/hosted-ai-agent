<!-- Changes a note in the same look that it has otherwise: each line is a field, and nobody sees Markdown signs. -->
<script lang="ts">
  import { tick, untrack } from "svelte";
  import Icon from "./Icon.svelte";
  import { fromLines, nextLine, toLines, type Line } from "./notes.ts";

  type Props = { source: string; save: (text: string) => unknown; cancel: () => void };
  let { source, save, cancel }: Props = $props();

  let count = 0;
  const keyed = (line: Line) => ({ ...line, key: count++ });
  let lines = $state(untrack(() => toLines(source).map(keyed)));
  if (untrack(() => lines.every((l) => l.kind === "blank"))) {
    lines = [keyed({ kind: "text", before: "", text: "", after: "", ticked: false })];
  }
  const fields: Record<number, HTMLTextAreaElement> = {};

  async function focus(key: number | undefined) {
    await tick();
    const field = key === undefined ? undefined : fields[key];
    field?.focus();
    field?.setSelectionRange(field.value.length, field.value.length);
  }

  function insert(index: number, like: Line, text = "") {
    const line = keyed({ ...nextLine(like), text });
    lines.splice(index, 0, line);
    void focus(line.key);
  }

  function remove(index: number) {
    lines.splice(index, 1);
  }

  /** Adds to the last list, or at the end if there is none. */
  function add() {
    const last = lines.findLastIndex((l) => l.kind === "task" || l.kind === "item");
    const at = last < 0 ? lines.length - 1 : last;
    insert(at + 1, lines[at] ?? { kind: "text", before: "", text: "", after: "", ticked: false });
  }

  function onkeydown(event: KeyboardEvent & { currentTarget: HTMLTextAreaElement }, index: number) {
    const line = lines[index];
    if (event.isComposing || line.kind === "raw") return;
    if (event.key === "Enter") {
      event.preventDefault();
      const { selectionStart, selectionEnd, value } = event.currentTarget;
      line.text = value.slice(0, selectionStart);
      insert(index + 1, line, value.slice(selectionEnd));
    } else if (event.key === "Backspace" && !line.text) {
      event.preventDefault();
      const before = lines.slice(0, index).findLast((l) => l.kind !== "blank");
      remove(index);
      void focus(before?.key);
    }
  }

  const bullet = ({ before }: Line) => before.match(/\d+[.)]/)?.[0] ?? "•";

  /** As high as its text. */
  function fit(node: HTMLTextAreaElement) {
    void node.value;
    const resize = () => {
      node.style.height = "0";
      node.style.height = `${node.scrollHeight}px`;
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(node.parentElement!);
    node.addEventListener("input", resize);
    return () => observer.disconnect();
  }
</script>

<form
  onsubmit={(event) => {
    event.preventDefault();
    save(fromLines(lines));
  }}
>
  <ul>
    {#each lines as line, i (line.key)}
      {#if line.kind !== "blank"}
        <li class={[line.kind, { ticked: line.ticked }]} style:--depth={line.before.search(/\S|$/)}>
          {#if line.kind === "task"}
            <input type="checkbox" aria-label="Done: {line.text}" bind:checked={line.ticked} />
          {:else if line.kind === "item"}
            <span class="bullet">{bullet(line)}</span>
          {/if}
          <textarea
            rows="1"
            aria-label={line.kind === "heading" ? "Heading" : "Line"}
            bind:this={fields[line.key]}
            bind:value={
              () => line.text, (text) => (line.text = line.kind === "raw" ? text : text.replace(/\n+/g, " "))
            }
            onkeydown={(event) => onkeydown(event, i)}
            {@attach fit}></textarea>
          <button
            type="button"
            class="ghost icon"
            aria-label="Remove {line.text}"
            title="Remove"
            onclick={() => remove(i)}
          >
            <Icon name="trash" size={18} />
          </button>
        </li>
      {/if}
    {/each}
  </ul>
  <div class="actions">
    <button type="button" class="ghost add" onclick={add}><Icon name="plus" size={18} /> Add</button>
    <button type="button" class="ghost" onclick={cancel}>Cancel</button>
    <button class="primary">Done</button>
  </div>
</form>

<style>
  form {
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  ul {
    min-height: 0;
    overflow-y: auto;
    margin: 0;
    padding: 0.2rem 1.25rem 1rem;
    list-style: none;
  }
  li {
    display: flex;
    align-items: flex-start;
    gap: 0.3rem;
    padding-left: calc(var(--depth) * 0.7rem);
  }
  li.heading:not(:first-child) {
    margin-top: 0.8rem;
  }
  li > input,
  .bullet {
    flex: none;
    width: 1.35rem;
    height: 1.35rem;
    margin: 0.5rem 0.2rem 0 0.3rem;
    accent-color: var(--accent);
    text-align: center;
    line-height: 1.35rem;
  }
  textarea {
    flex: 1;
    min-width: 0;
    padding: 0.4rem 0.5rem;
    overflow: hidden;
    line-height: 1.45;
    resize: none;
    background: none;
    border-color: transparent transparent var(--line);
    border-radius: 0;
  }
  textarea:focus {
    background: var(--surface);
    border-color: var(--accent);
    border-radius: 10px;
    outline: none;
  }
  .heading textarea {
    font-weight: 700;
  }
  .ticked textarea {
    color: var(--muted);
    text-decoration: line-through;
  }
  .raw textarea {
    font-family: ui-monospace, "Cascadia Code", Consolas, monospace;
    font-size: 0.88rem;
  }
  li button {
    color: var(--muted);
  }
  .actions {
    display: flex;
    gap: 0.5rem;
    padding: 0.7rem 1.25rem max(0.9rem, env(safe-area-inset-bottom));
    border-top: 1px solid var(--line);
  }
  .add {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    margin-right: auto;
    color: var(--accent);
  }
</style>
