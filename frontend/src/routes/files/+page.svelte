<script lang="ts">
  import { goto, invalidate } from "$app/navigation";
  import { api, type StoredFile } from "#lib/api.ts";
  import { app } from "#lib/app.svelte.ts";
  import { downloadUrl, size, when } from "#lib/format.ts";
  import Panel from "#lib/Panel.svelte";
  import Row from "#lib/Row.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();

  function useInChat(file: StoredFile) {
    app.draft().attach(file);
    return goto(app.chatPath);
  }

  async function remove(file: StoredFile) {
    await api(`/api/files/${file.id}`, { method: "DELETE" });
    await invalidate("app:files");
  }
</script>

<Panel title="Files">
  <ul>
    {#each data.files as file (file.id)}
      <Row title={file.name} hint="{file.origin}, {size(file.size)}, {when(file.created_at)}">
        <a class="button" href={downloadUrl(file.id)} download={file.name}>Download</a>
        <button onclick={() => app.act(() => useInChat(file))}>Use in chat</button>
        <button onclick={() => app.act(() => remove(file))}>Delete</button>
      </Row>
    {:else}
      <li>Files that you upload or the agent creates appear here.</li>
    {/each}
  </ul>
</Panel>
