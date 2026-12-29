import { cubicInOut } from "svelte/easing";
import { prefersReducedMotion } from "svelte/motion";
import { crossfade } from "svelte/transition";

/** Moves the agent's face from the middle of a new chat to its place under the messages. */
export const [botOut, botIn] = crossfade({
  duration: () => (prefersReducedMotion.current ? 0 : 520),
  easing: cubicInOut,
  fallback: () => ({ duration: 0 }),
});
