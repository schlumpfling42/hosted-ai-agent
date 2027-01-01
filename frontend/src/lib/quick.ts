import { goto } from "$app/navigation";
import { api, type StoredFile } from "./api.ts";
import { app } from "./app.svelte.ts";
import { at } from "./at.ts";
import { pickPhoto } from "./photo.ts";

/**
 * Makes a link to the photo panel open the camera at once, and the panel with the photo after that. Browsers allow that
 * only as part of the press.
 */
export function snap(event: MouseEvent) {
  if (event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  pickPhoto(true, async (taken) => {
    app.photo = taken;
    await goto(at("/photo"));
  });
}

/** Moves a finished quick prompt or scheduled result to the chats, and opens it there. */
export async function continueAsChat(id: string) {
  await api(`/api/conversations/${id}`, { method: "PATCH", body: { quick: false } });
  app.history = app.history.filter((e) => e.id !== id);
  await Promise.all([app.loadChats(), app.loadSchedules()]);
  await goto(at(`/chat/${id}`));
}

/** Attaches a file to the message box of the chat that was open last, and goes there. */
export function useInChat(file: StoredFile) {
  app.draft().attach(file);
  return goto(at(app.chatPath));
}
