<script lang="ts">
  import { app } from "#lib/app.svelte.ts";
  import Panel from "#lib/Panel.svelte";
  import Result from "#lib/Result.svelte";
  import type { PageProps } from "./$types";

  let { data }: PageProps = $props();
</script>

<Panel title={data.result?.title ?? ""}>
  {#if data.chat && data.result}
    <Result
      chat={data.chat}
      result={data.result}
      list={app.schedules.flatMap((s) => s.results)}
      back={{ path: "/scheduled", label: "All scheduled tasks" }}
    />
  {/if}
</Panel>
