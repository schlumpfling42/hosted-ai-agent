// See https://svelte.dev/docs/kit/types#app.d.ts
// for information about these interfaces
declare global {
  namespace App {
    // interface Error {}
    // interface Locals {}
    interface PageData {
      chat?: import("#lib/chat.svelte.ts").Chat | null;
    }
    interface PageState {
      /** What of the menu is open on a phone. As part of the history, the back button closes it. */
      menu?: "chats" | "more";
    }
    // interface Platform {}
  }
}

export {};
