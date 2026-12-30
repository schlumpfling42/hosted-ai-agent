const TICK = 50;
const WINDOW = 3000 / TICK;

/** Notices when someone has finished speaking. It gets the loudness, from 0 to 1, every 50 ms. */
export class PauseDetector {
  static readonly tick = TICK;
  #recent: number[] = [];
  #time = 0;
  #loud = 0;
  #quiet = 0;
  #heard = false;

  /** "silence" means that nobody has said anything, and "done" that someone has, and then paused. */
  next(level: number): "listening" | "done" | "silence" {
    this.#time += TICK;
    this.#recent.push(level);
    if (this.#recent.length > WINDOW) this.#recent.shift();
    // Speech has short gaps, so the quietest moment of the last seconds is the noise in the room.
    const speaking = level > Math.max(0.01, 2.5 * Math.min(...this.#recent));
    this.#loud = speaking ? this.#loud + TICK : 0;
    this.#quiet = speaking ? 0 : this.#quiet + TICK;
    if (this.#loud >= 150) this.#heard = true; // A click is shorter.
    if (this.#time >= 60_000) return this.#heard ? "done" : "silence";
    if (!this.#heard) return this.#time >= 8000 ? "silence" : "listening";
    return this.#quiet >= 1500 ? "done" : "listening";
  }
}
