<script lang="ts">
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { goto, invalidate } from "$app/navigation";
  import { api, type StoredFile } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import { at } from "#lib/at.ts";
  import { downloadUrl, isImage, size, when } from "#lib/format.ts";
  import Icon from "#lib/Icon.svelte";
  import { quick, shuffle } from "#lib/motion.ts";
  import { isNote } from "#lib/notes.ts";
  import Panel from "#lib/Panel.svelte";
  import Row from "#lib/Row.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
  let files = $derived(data.files);
  let filter = $state("");
  const shown = $derived(files.filter((f) => f.name.toLowerCase().includes(filter.trim().toLowerCase())));

  function useInChat(file: StoredFile) {
    app.draft().attach(file);
    return goto(at(app.chatPath));
  }

  async function remove(file: StoredFile) {
    files = files.filter((f) => f.id !== file.id);
    try {
      await api(`/api/files/${file.id}`, { method: "DELETE" });
      await app.loadNotes();
    } finally {
      await invalidate("app:files");
    }
  }
</script>

<Panel title="Files">
  {#if data.files.length > 5}
    <input type="search" placeholder="Find a file" aria-label="Find a file" bind:value={filter} />
  {/if}
  <ul>
    {#each shown as file (file.id)}
      <li transition:slide={quick()} animate:flip={shuffle()}>
        <Row title={file.name} hint="{file.origin}, {size(file.size)}, {when(file.created_at)}">
          {#snippet before()}
            {#if isImage(file.mime)}
              <img src={downloadUrl(file.id)} alt="" loading="lazy" />
            {:else}
              <span class="kind">
                {file.name.includes(".") ? file.name.split(".").pop()?.slice(0, 4) : "file"}
              </span>
            {/if}
          {/snippet}
          {#if isNote(file.name)}<a class="button" href={at(`/note/${file.id}`)}>Open</a>{/if}
          <button onclick={() => app.act(() => useInChat(file))}>Use in chat</button>
          <a
            class="button ghost icon"
            href={downloadUrl(file.id)}
            download={file.name}
            aria-label="Download {file.name}"
          >
            <Icon name="download" />
          </a>
          <button
            class="ghost icon"
            aria-label="Delete {file.name}"
            onclick={() => app.act(() => remove(file))}
          >
            <Icon name="trash" />
          </button>
        </Row>
      </li>
    {:else}
      <li class="hint">
        {filter ? "No file has that in its name." : "Files that you upload or the agent creates appear here."}
      </li>
    {/each}
  </ul>
</Panel>

<style>
  input {
    width: 100%;
    margin-bottom: 0.8rem;
    padding: 0.5rem 0.9rem;
  }
  img,
  .kind {
    width: 2.8rem;
    height: 2.8rem;
    border-radius: 10px;
    object-fit: cover;
  }
  .kind {
    display: grid;
    place-content: center;
    font-size: 0.78rem;
    font-weight: 700;
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 15%, transparent);
  }
</style>
