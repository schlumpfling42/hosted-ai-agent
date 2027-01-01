<!-- The history: chats, quick prompts, results of scheduled tasks and files, each with what came of it. -->
<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { goto } from "$app/navigation";
  import { api, type PastEntry, type StoredFile } from "./api.ts";
  import { app } from "./app.svelte.ts";
  import { at } from "./at.ts";
  import { forget } from "./chat.svelte.ts";
  import DeleteButton from "./DeleteButton.svelte";
  import { downloadUrl, isImage, size, when } from "./format.ts";
  import Icon, { type IconName } from "./Icon.svelte";
  import { quick, shuffle } from "./motion.ts";
  import { isNote } from "./notes.ts";
  import { continueAsChat } from "./quick.ts";

  let { entries }: { entries: PastEntry[] } = $props();

  const KINDS: Record<PastEntry["kind"], { icon: IconName; label: string }> = {
    chat: { icon: "chat", label: "Chat" },
    quick: { icon: "bolt", label: "Quick" },
    scheduled: { icon: "clock", label: "Scheduled" },
    file: { icon: "file", label: "File" },
  };

  function useInChat(file: StoredFile) {
    app.draft().attach(file);
    return goto(at(app.chatPath));
  }

  async function remove({ kind, id }: PastEntry) {
    if (app.past) app.past = { ...app.past, entries: app.past.entries.filter((e) => e.id !== id) };
    try {
      await api(`/api/${kind === "file" ? "files" : "conversations"}/${id}`, { method: "DELETE" });
      if (kind === "chat") forget(id);
    } finally {
      await app.loadLists();
    }
  }
</script>

<ul>
  {#each entries as entry (entry.id)}
    {const { icon, label } = $derived(KINDS[entry.kind])}
    {const title = $derived(entry.kind === "file" ? entry.name : entry.title)}
    <li transition:slide={quick()} animate:flip={shuffle()}>
      <span class="mark">
        {#if entry.kind === "file" && isImage(entry.mime)}
          <img src={downloadUrl(entry.id)} alt="" loading="lazy" />
        {:else}
          <Icon name={icon} />
        {/if}
      </span>
      <div class="what">
        <strong>
          {#if entry.kind !== "file"}
            <a href={at(entry.path)}>{title}</a>
          {:else if isNote(entry.name)}
            <a href={at(`/note/${entry.id}`)}>{title}</a>
          {:else}
            <a href={downloadUrl(entry.id)} download={entry.name}>{title}</a>
          {/if}
        </strong>
        {#if entry.kind !== "file"}
          {#if entry.running}
            <p class="running">{entry.waiting ? "Waiting for your answer" : "Working on it"}</p>
          {:else if entry.note}
            <p class={{ error: entry.outcome === "error" }}>{entry.note}</p>
          {/if}
        {/if}
        <span class="hint">
          {entry.kind === "file"
            ? `${entry.origin === "generated" ? "Made by the agent" : "Uploaded"}, ${size(entry.size)}`
            : label},
          <time datetime={entry.at}>{when(entry.at)}</time>
        </span>
      </div>
      {#if entry.kind === "file"}
        <button
          class="ghost icon"
          aria-label="Use in chat: {title}"
          title="Use in chat"
          onclick={() => app.act(() => useInChat(entry))}
        >
          <Icon name="clip" />
        </button>
      {:else if entry.kind !== "chat" && !entry.running}
        <button
          class="ghost icon"
          aria-label="Continue as a chat: {title}"
          title="Continue as a chat"
          onclick={() => app.act(() => continueAsChat(entry.id))}
        >
          <Icon name="chat" />
        </button>
      {/if}
      {#if entry.kind === "file" || !entry.running}
        <DeleteButton
          label="Delete {title}"
          files={entry.kind === "file" ? 0 : entry.files}
          question={entry.kind === "chat" ? "Delete chat?" : ""}
          remove={() => remove(entry)}
        />
      {/if}
    </li>
  {/each}
</ul>

<style>
  li {
    display: flex;
    align-items: flex-start;
    gap: 0.2rem;
    padding: 0.7rem 0.5rem 0.7rem 0.9rem;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
  }
  .mark {
    display: grid;
    place-items: center;
    flex: none;
    width: 2rem;
    min-height: 1.45rem;
    margin-right: 0.5rem;
    color: var(--accent);
  }
  img {
    width: 2rem;
    height: 2rem;
    margin-top: 0.2rem;
    border-radius: 8px;
    object-fit: cover;
  }
  .what {
    flex: 1;
    min-width: 0;
    line-height: 1.45;
    overflow-wrap: anywhere;
  }
  strong {
    display: block;
    font-weight: 600;
  }
  strong a:not(:hover) {
    color: inherit;
    text-decoration: none;
  }
  /* The rest is on the page of the entry. */
  strong,
  p {
    display: -webkit-box;
    overflow: hidden;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
  }
  p {
    margin: 0;
  }
  .running {
    font-weight: 600;
    color: var(--warm);
  }
  .hint {
    font-size: 0.82rem;
  }
</style>
