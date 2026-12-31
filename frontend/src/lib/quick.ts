import { goto } from "$app/navigation";
import { api } from "./api.ts";
import { app } from "./app.svelte.ts";
import { at } from "./at.ts";

/** Moves a finished quick prompt or scheduled result to the chats, and opens it there. */
export async function continueAsChat(id: string) {
  await api(`/api/conversations/${id}`, { method: "PATCH", body: { quick: false } });
  app.history = app.history.filter((e) => e.id !== id);
  await Promise.all([app.loadChats(), app.loadSchedules()]);
  await goto(at(`/chat/${id}`));
}
