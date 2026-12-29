import { cubicOut } from "svelte/easing";
import { prefersReducedMotion } from "svelte/motion";

const ms = (duration: number) => (prefersReducedMotion.current ? 0 : duration);

/** Settings for Svelte's transitions. They do nothing for people who asked for less motion. */
export const rise = (y = 14) => ({
  y: prefersReducedMotion.current ? 0 : y,
  duration: ms(320),
  easing: cubicOut,
});
export const quick = () => ({ duration: ms(180), easing: cubicOut });
export const shuffle = () => ({ duration: ms(260), easing: cubicOut });
