import { transcribe } from "./api.ts";
import { PauseDetector } from "./pause.ts";

// Chrome and Firefox record the first, Safari the second.
const FORMATS = ["audio/webm;codecs=opus", "audio/mp4"];

/** Browsers offer the microphone only on https addresses and on localhost. */
export const canRecord = Boolean(globalThis.navigator?.mediaDevices && globalThis.MediaRecorder);

/** Records one message at a time, and turns it into text. */
export class Voice {
  state = $state<"off" | "starting" | "listening" | "writing">("off");
  /** How loud it is right now, from 0 to 1. */
  level = $state(0);
  #cancel: AbortController | null = null;
  #finish: (() => void) | null = null;

  /** Ends the recording and keeps it. */
  finish() {
    this.#finish?.();
  }

  cancel() {
    this.#cancel?.abort();
  }

  /** Resolves with what was said, or with an empty string after a cancel. */
  async listen(): Promise<string> {
    if (this.state !== "off") return "";
    const { signal } = (this.#cancel = new AbortController());
    this.state = "starting";
    try {
      const audio = await this.#record(signal);
      if (signal.aborted) return "";
      this.state = "writing";
      const text = audio && (await transcribe(audio, signal));
      if (!text) throw new Error("I didn't hear anything. Try again a little closer to the microphone.");
      return text;
    } catch (error) {
      if (signal.aborted) return "";
      throw error;
    } finally {
      this.state = "off";
    }
  }

  /** Returns null if nobody spoke. */
  async #record(signal: AbortSignal): Promise<Blob | null> {
    const stream = await openMicrophone(signal);
    if (!stream) return null;
    const context = new AudioContext();
    let timer: ReturnType<typeof setInterval> | undefined;
    try {
      const mimeType = FORMATS.find((format) => MediaRecorder.isTypeSupported(format));
      const recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 32_000 });
      const analyser = new AnalyserNode(context, { fftSize: 2048 });
      context.createMediaStreamSource(stream).connect(analyser);
      const wave = new Float32Array(analyser.fftSize);
      const pause = new PauseDetector();

      return await new Promise<Blob | null>((resolve, reject) => {
        const parts: Blob[] = [];
        let empty = false;
        const stop = () => {
          if (recorder.state !== "inactive") recorder.stop();
        };
        recorder.ondataavailable = ({ data }) => parts.push(data);
        recorder.onerror = () => reject(new Error("The recording failed"));
        // Also runs when the microphone is taken away, such as by a phone call.
        recorder.onstop = () => resolve(empty ? null : new Blob(parts, { type: recorder.mimeType }));
        signal.addEventListener("abort", stop);
        this.#finish = stop;
        timer = setInterval(() => {
          analyser.getFloatTimeDomainData(wave);
          const loudness = Math.sqrt(wave.reduce((sum, x) => sum + x * x, 0) / wave.length);
          this.level = Math.min(1, loudness * 6);
          const heard = pause.next(loudness);
          empty = heard === "silence";
          if (heard !== "listening") stop();
        }, PauseDetector.tick);
        recorder.start();
        this.state = "listening";
      });
    } finally {
      clearInterval(timer);
      this.#finish = null;
      this.level = 0;
      for (const track of stream.getTracks()) track.stop();
      void context.close();
    }
  }
}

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
