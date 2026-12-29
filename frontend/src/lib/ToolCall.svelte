<script lang="ts">
  import type { ToolCall, ToolResult } from "./api.ts";
  import { downloadUrl, size, toolName } from "./format.ts";

  let { call, result }: { call: ToolCall; result?: ToolResult } = $props();
  const outcome = $derived(!result ? "…" : result.is_error ? "(failed)" : "✓");
</script>

<div>
  <details>
    <summary class={{ error: result?.is_error }}>{toolName(call.name)} {outcome}</summary>
    <pre>{JSON.stringify(call.input, null, 2)}</pre>
    {#if result}<pre>{result.text}</pre>{/if}
  </details>
  {#if result?.files?.length}
    <div class="files">
      {#each result.files as file (file.id)}
        <a class="button" href={downloadUrl(file.id)} download={file.name}>
          ⬇ {file.name} ({size(file.size)})
        </a>
      {/each}
    </div>
  {/if}
</div>

<style>
  details {
    color: var(--muted);
    font-size: 0.9rem;
  }
  summary {
    cursor: pointer;
  }
  pre {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    max-height: 18rem;
    overflow-y: auto;
  }
  .files {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin-top: 0.6rem;
  }
  .button {
    overflow-wrap: anywhere;
  }
</style>
