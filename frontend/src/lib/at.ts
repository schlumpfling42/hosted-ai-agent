import { resolve } from "$app/paths";

const base = resolve("/(start)").replace(/\/$/, "");

/** Puts the path that the service runs under, such as /agent, in front of an address. */
export const at = (path: string) => base + path;
