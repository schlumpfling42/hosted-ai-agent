import { expect, test } from "vitest";
import { PauseDetector } from "./pause.ts";

/** Plays [loudness, milliseconds] parts, and tells how it ended and when. */
function play(...parts: [number, number][]) {
  return playWith(new PauseDetector(), ...parts);
}

function playWith(detector: PauseDetector, ...parts: [number, number][]) {
  let time = 0;
  for (const [level, length] of parts) {
    for (let t = 0; t < length; t += PauseDetector.tick) {
      time += PauseDetector.tick;
      const result = detector.next(level);
      if (result !== "listening") return [result, time];
    }
  }
  return ["listening", time];
}

test("ends after a pause, but not between words", () => {
  expect(play([0, 1000], [0.1, 800], [0.002, 700], [0.1, 600], [0.002, 5000])).toEqual(["done", 4600]);
});

test("gives up when nobody speaks, also after a click", () => {
  expect(play([0.001, 1000], [0.3, 100], [0.001, 20_000])).toEqual(["silence", 8000]);
});

test("hears the pause in a noisy room", () => {
  expect(play([0.03, 1000], [0.2, 1000], [0.03, 5000])).toEqual(["done", 3500]);
});

test("stops after a minute", () => {
  const words = Array.from({ length: 200 }, (): [number, number][] => [
    [0.1, 400],
    [0.002, 200],
  ]);
  expect(play(...words.flat())).toEqual(["done", 60_000]);
});

test("waits longer when asked to, and tells how long it has been quiet", () => {
  const detector = new PauseDetector(3000, 300_000);
  expect(playWith(detector, [0, 200], [0.1, 1000], [0.002, 2000])).toEqual(["listening", 3200]);
  expect([detector.heard, detector.quiet]).toEqual([true, 2000]);
  expect(playWith(detector, [0.1, 500], [0.002, 5000])).toEqual(["done", 3500]);
});
