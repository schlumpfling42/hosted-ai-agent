<script lang="ts">
  import { slide } from "svelte/transition";
  import type { ToolCall, ToolResult } from "./api.ts";
  import { at } from "./at.ts";
  import { describeTool, downloadUrl, duration, size } from "./format.ts";
  import Icon from "./Icon.svelte";
  import { quick } from "./motion.ts";
  import { isNote } from "./notes.ts";

  type Props = { call: ToolCall; result?: ToolResult; from?: number; to?: number; stopped?: boolean };
  let { call, result, from, to, stopped }: Props = $props();
  let open = $state(false);
  const status = $derived.by(() => {
    if (result?.denied) return "denied";
    if (result) return result.is_error ? "failed" : "done";
    return stopped ? "stopped" : "running";
  });
  const seconds = $derived(from && to ? to - from : 0);
</script>

<div>
  <button class="ghost line" aria-expanded={open} onclick={() => (open = !open)}>
    <span class={["status", status]}>
      {#if status === "done"}<Icon name="check" size={13} />{/if}
      {#if ["failed", "denied", "stopped"].includes(status)}<Icon name="close" size={13} />{/if}
    </span>
    {describeTool(call.name, call.input, status === "done")}
    {#if status === "failed"}<span class="error">didn't work</span>{/if}
    {#if status === "denied"}<span>not allowed</span>{/if}
    {#if status === "stopped"}<span>stopped</span>{/if}
    {#if seconds >= 1 && status !== "denied"}<span class="time">{duration(seconds)}</span>{/if}
  </button>
  {#if open}
    <div class="details" transition:slide={quick()}>
      <pre>{JSON.stringify(call.input, null, 2)}</pre>
      {#if result}<pre>{result.text}</pre>{/if}
    </div>
  {/if}
  {#if result?.files?.length}
    <div class="files">
      {#each result.files as file (file.id)}
        {#if isNote(file.name, file.size)}
          <a class="file" href={at(`/note/${file.id}`)}>
            <span class="kind"><Icon name="list" /></span>
            <span class="name">{file.name}<small>Open</small></span>
            <Icon name="chevron" />
          </a>
        {:else}
          <a class="file" href={downloadUrl(file.id)} download={file.name}>
            <span class="kind">{file.name.split(".").pop()?.slice(0, 4)}</span>
            <span class="name">{file.name}<small>{size(file.size)}</small></span>
            <Icon name="download" />
          </a>
        {/if}
      {/each}
    </div>
  {/if}
</div>

<style>
  .status {
    display: grid;
    place-content: center;
    width: 1.25rem;
    height: 1.25rem;
    border-radius: 50%;
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 16%, transparent);
  }
  .running {
    background: none;
    border: 2px solid var(--line);
    border-top-color: var(--warm);
    animation: spin 0.8s linear infinite;
  }
  .failed {
    color: var(--bad);
    background: color-mix(in srgb, var(--bad) 16%, transparent);
  }
  .denied,
  .stopped {
    color: var(--muted);
    background: var(--sunken);
  }
  .time {
    opacity: 0.7;
  }
  .details pre {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    max-height: 18rem;
    overflow-y: auto;
  }
  .files {
    display: flex;
    flex-wrap: wrap;
    gap: 0.6rem;
    margin-top: 0.5rem;
  }
  .file {
    display: flex;
    align-items: center;
    gap: 0.8rem;
    min-width: min(19rem, 100%);
    max-width: 100%;
    padding: 0.7rem 0.9rem 0.7rem 0.7rem;
    color: inherit;
    text-decoration: none;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    transition:
      transform 0.2s,
      border-color 0.2s,
      box-shadow 0.2s;
    animation: pop 0.45s cubic-bezier(0.2, 1.5, 0.4, 1);
  }
  .file:hover {
    transform: translateY(-2px);
    border-color: var(--accent);
    box-shadow: var(--shadow);
  }
  .kind {
    display: grid;
    place-content: center;
    width: 2.6rem;
    height: 2.6rem;
    border-radius: 9px;
    font-size: 0.75rem;
    font-weight: 700;
    color: var(--on-accent);
    background: var(--accent);
  }
  .name {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
    font-weight: 600;
    line-height: 1.3;
  }
  small {
    display: block;
    font-weight: 400;
    color: var(--muted);
  }
  @keyframes spin {
    to {
      transform: rotate(1turn);
    }
  }
  @keyframes pop {
    from {
      opacity: 0;
      transform: scale(0.9);
    }
  }
</style>
