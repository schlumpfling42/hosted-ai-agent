import { transcribe } from "./api.ts";
import { PauseDetector } from "./pause.ts";
import { listenOnPhone, phoneListens, PhoneUnavailable } from "./phone-speech.ts";

// Chrome and Firefox record the first, Safari the second.
const FORMATS = ["audio/webm;codecs=opus", "audio/mp4"];

/** With live text, a new part begins at the first short pause after this many milliseconds. */
const PART = 6000;

/** Browsers offer the microphone only on https addresses and on localhost. */
export const canRecord = Boolean(globalThis.navigator?.mediaDevices && globalThis.MediaRecorder);

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * A stretch of the recording. The speech server takes longer for longer recordings, so live text comes from short parts,
 * and only the newest one is still being worked on.
 */
class Part {
  text = "";
  /** Its text is final. */
  settled = false;
  closed = false;
  readonly started = Date.now();
  /** When someone last spoke in it. */
  spoken = 0;
  /** Until when the text covers it. */
  #covered = 0;
  #saved = 0;
  #chunks: Blob[] = [];
  #recorder: MediaRecorder;

  constructor(stream: MediaStream, live: boolean, onend: (error?: Error) => void) {
    const mimeType = FORMATS.find((format) => MediaRecorder.isTypeSupported(format));
    this.#recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 32_000 });
    this.#recorder.ondataavailable = ({ data }) => {
      this.#chunks.push(data);
      this.#saved = Date.now();
    };
    this.#recorder.onerror = () => onend(new Error("The recording failed"));
    // Also runs when the microphone is taken away, such as by a phone call.
    this.#recorder.onstop = () => {
      this.closed = true;
      onend();
    };
    if (live) this.#recorder.start(250);
    else this.#recorder.start();
  }

  stop() {
    if (this.#recorder.state !== "inactive") this.#recorder.stop();
  }

  /** Whether everything that was said in it is in the text. The end of a word can be too quiet to notice. */
  get #complete() {
    return this.#covered > this.spoken + 400;
  }

  /** Brings the text up to date. Returns whether there was anything to do. */
  async update(signal: AbortSignal): Promise<boolean> {
    if (this.spoken && !this.#complete) {
      const { closed } = this;
      const saved = this.#saved;
      if (!closed && saved <= this.#covered) return false;
      this.text = await transcribe(new Blob(this.#chunks, { type: this.#recorder.mimeType }), signal);
      this.#covered = closed ? Infinity : saved;
      if (closed) this.settled = true;
      return true;
    }
    if (this.closed) this.settled = true;
    return this.closed;
  }
}

let phoneWorks = phoneListens;

/** Records one message at a time, and turns it into text. */
export class Voice {
  state = $state<"off" | "starting" | "listening" | "writing">("off");
  /** How loud it is right now, from 0 to 1. */
  level = $state(0);
  /** The phone failed after someone began to speak, so they have to say it again. */
  again = $state(false);
  #cancel: AbortController | null = null;
  #finish: (() => void) | null = null;

  /** Ends the recording and keeps it. */
  finish() {
    this.#finish?.();
  }

  cancel() {
    this.#cancel?.abort();
  }

  /**
   * Resolves with what was said, or with an empty string after a cancel. `onText` gets the text so far while someone
   * still speaks, and later words can change it. With it, people get more time to think.
   *
   * With `phone`, the phone itself listens, in that language. If it can't, the speech server does.
   */
  async listen(onText?: (text: string) => void, phone?: { language: string }): Promise<string> {
    if (this.state !== "off") return "";
    const { signal } = (this.#cancel = new AbortController());
    this.state = "starting";
    this.again = false;
    try {
      const text =
        (phone && phoneWorks ? await this.#askPhone(signal, phone.language, onText) : null) ??
        (await this.#record(signal, onText));
      if (signal.aborted) return "";
      if (!text) throw new Error("I didn't hear anything. Try again a little closer to the microphone.");
      return text;
    } catch (error) {
      if (signal.aborted) return "";
      throw error;
    } finally {
      this.state = "off";
    }
  }

  /** Returns null if the speech server has to do it. */
  async #askPhone(signal: AbortSignal, language: string, onText?: (text: string) => void) {
    try {
      return await listenOnPhone({
        language,
        signal,
        onText,
        onStart: (finish) => {
          this.state = "listening";
          this.level = 0.3; // The phone doesn't tell how loud it is.
          this.#finish = () => {
            this.state = "writing";
            finish();
          };
        },
      });
    } catch (error) {
      if (!(error instanceof PhoneUnavailable)) throw error;
      if (error.lasting) phoneWorks = false;
      this.again = this.state !== "starting";
      this.state = "starting";
      return null;
    } finally {
      this.#finish = null;
      this.level = 0;
    }
  }

  async #record(signal: AbortSignal, onText?: (text: string) => void): Promise<string> {
    const stream = await openMicrophone(signal);
    if (!stream) return "";
    const context = new AudioContext();
    let timer: ReturnType<typeof setInterval> | undefined;
    const release = () => {
      clearInterval(timer);
      this.#finish = null;
      this.level = 0;
      for (const track of stream.getTracks()) track.stop();
      if (context.state !== "closed") void context.close();
    };
    try {
      const live = onText !== undefined;
      const analyser = new AnalyserNode(context, { fftSize: 2048 });
      context.createMediaStreamSource(stream).connect(analyser);
      const wave = new Float32Array(analyser.fftSize);
      const pause = live ? new PauseDetector(3000, 300_000) : new PauseDetector();
      const parts: Part[] = [];
      let failure: Error | undefined;
      let ended = false;
      let silent = false;

      const end = () => {
        if (ended) return;
        ended = true;
        parts.at(-1)?.stop();
        release();
        if (!signal.aborted) this.state = "writing";
      };
      const begin = () => {
        const part = new Part(stream, live, (error) => {
          failure ??= error;
          if (error || part === parts.at(-1)) end();
        });
        parts.push(part);
      };
      begin();
      signal.addEventListener("abort", end);
      this.#finish = end;
      this.state = "listening";
      timer = setInterval(() => {
        analyser.getFloatTimeDomainData(wave);
        const loudness = Math.sqrt(wave.reduce((sum, x) => sum + x * x, 0) / wave.length);
        this.level = Math.min(1, loudness * 6);
        const heard = pause.next(loudness);
        const part = parts.at(-1)!;
        if (pause.heard && pause.quiet === 0) part.spoken = Date.now();
        silent = heard === "silence";
        if (heard !== "listening") end();
        else if (live && part.spoken && pause.quiet >= 500 && Date.now() - part.started > PART) {
          begin(); // First, so that nothing is lost in between.
          part.stop();
        }
      }, PauseDetector.tick);

      while (!signal.aborted) {
        if (failure) throw failure;
        const part = parts.find((p) => !p.settled);
        if (!part) break;
        // Someone who stops by hand may have spoken too quietly to be noticed, so let the server decide.
        if (part.closed && !pause.heard && !silent) part.spoken ||= Date.now();
        let changed = false;
        if (live || part.closed) {
          try {
            changed = await part.update(signal);
          } catch (error) {
            // A later try covers the same words, unless the part is complete.
            if (part.closed) throw error;
            await sleep(1000);
          }
        }
        if (changed && !signal.aborted) onText?.(join(parts));
        if (!changed) await sleep(100);
      }
      return join(parts);
    } finally {
      release();
    }
  }
}

const join = (parts: Part[]) =>
  parts
    .map((part) => part.text)
    .filter(Boolean)
    .join(" ");

/** Returns null after a cancel, which also works while the browser still asks for permission. */
async function openMicrophone(signal: AbortSignal): Promise<MediaStream | null> {
  const opening = navigator.mediaDevices.getUserMedia({ audio: true });
  const cancelled = new Promise<null>((resolve) => signal.addEventListener("abort", () => resolve(null)));
  try {
    const stream = await Promise.race([opening, cancelled]);
    // Permission can still come after the cancel. Don't leave the microphone on then.
    if (!stream) opening.then((late) => late.getTracks().forEach((track) => track.stop())).catch(() => {});
    return stream;
  } catch (error) {
    const name = error instanceof DOMException ? error.name : "";
    if (name === "NotAllowedError")
      throw new Error("The microphone is blocked. Allow it for this site in the browser's settings.");
    if (name === "NotFoundError") throw new Error("No microphone was found.");
    throw error;
  }
}
