const TICK = 50;
const WINDOW = 3000 / TICK;

/**
 * Notices when someone has finished speaking. It gets the loudness, from 0 to 1, every 50 ms. `pause` is how long they
 * have to be quiet, and `limit` how long they can speak at most, both in milliseconds.
 */
export class PauseDetector {
  static readonly tick = TICK;
  /** Whether anyone has spoken yet. */
  heard = false;
  /** For how many milliseconds it has been quiet. */
  quiet = 0;
  #recent: number[] = [];
  #time = 0;
  #loud = 0;
  #pause: number;
  #limit: number;

  constructor(pause = 1500, limit = 60_000) {
    this.#pause = pause;
    this.#limit = limit;
  }

  /** "silence" means that nobody has said anything, and "done" that someone has, and then paused. */
  next(level: number): "listening" | "done" | "silence" {
    this.#time += TICK;
    this.#recent.push(level);
    if (this.#recent.length > WINDOW) this.#recent.shift();
    // Speech has short gaps, so the quietest moment of the last seconds is the noise in the room.
    const speaking = level > Math.max(0.01, 2.5 * Math.min(...this.#recent));
    this.#loud = speaking ? this.#loud + TICK : 0;
    this.quiet = speaking ? 0 : this.quiet + TICK;
    if (this.#loud >= 150) this.heard = true; // A click is shorter.
    if (this.#time >= this.#limit) return this.heard ? "done" : "silence";
    if (!this.heard) return this.#time >= 8000 ? "silence" : "listening";
    return this.quiet >= this.#pause ? "done" : "listening";
  }
}
