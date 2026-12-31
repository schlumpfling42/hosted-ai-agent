<script lang="ts">
  import { at } from "#lib/at.ts";
  import { page } from "$app/state";
</script>

<svelte:head><title>Not available</title></svelte:head>

<div>
  <h1>{page.status === 404 ? "Page not found" : "This page didn't load"}</h1>
  <p>{page.error?.message}</p>
  <a class="button" href={at("/")}>Start again</a>
</div>

<style>
  div {
    padding: 2rem;
  }
</style>
