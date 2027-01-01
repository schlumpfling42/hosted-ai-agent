/** The browser's own speech recognition. TypeScript doesn't know all of it, because it isn't a standard yet. */
type Recognition = EventTarget & {
  lang: string;
  interimResults: boolean;
  start(): void;
  stop(): void;
  abort(): void;
};
type ResultEvent = Event & { results: ArrayLike<ArrayLike<{ transcript: string }>> };
type ErrorEvent = Event & { error: string };

const { SpeechRecognition, webkitSpeechRecognition } = globalThis as unknown as Record<
  string,
  (new () => Recognition) | undefined
>;
const Recognizer = SpeechRecognition ?? webkitSpeechRecognition;

/** Only phones and tablets with Android. Computers keep the speech server, which knows the names of devices. */
export const phoneListens = Boolean(Recognizer) && /Android/.test(globalThis.navigator?.userAgent ?? "");

/** How long the phone may take to turn on the microphone, and to finish after the end. */
const PATIENCE = 5000;

/** The phone can't do it, but the speech server may. */
export class PhoneUnavailable extends Error {
  /** It won't work the next time either. */
  lasting: boolean;
  constructor(reason: string) {
    super(reason);
    this.lasting = reason === "service-not-allowed" || reason === "language-not-supported";
  }
}

/** Finds the person's variant of a language, such as en-US for en. */
export function variant(language: string, preferred: readonly string[]): string {
  if (!language) return preferred[0] ?? "";
  return preferred.find((p) => p.toLowerCase().split("-")[0] === language.toLowerCase()) ?? language;
}

/**
 * Listens to one utterance. The phone decides when it ends. Resolves with an empty string if nobody spoke or after a
 * cancel, and throws `PhoneUnavailable` if the phone failed before it understood anything.
 */
export async function listenOnPhone(options: {
  language: string;
  signal: AbortSignal;
  onStart: (finish: () => void) => void;
  onText?: (text: string) => void;
}): Promise<string> {
  const { language, signal, onStart, onText } = options;
  // Until someone answers the browser's question about the microphone, a wait says nothing about the phone.
  const allowed = await navigator.permissions
    .query({ name: "microphone" as PermissionName })
    .then((p) => p.state === "granted")
    .catch(() => false);
  if (signal.aborted) return "";

  return new Promise((resolve, reject) => {
    const recognition = new Recognizer!();
    recognition.lang = variant(language, navigator.languages);
    recognition.interimResults = true;
    let text = "";
    let started = false;
    let problem = "";
    let timer: ReturnType<typeof setTimeout> | undefined;

    const settle = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", cancel);
      if (signal.aborted) return resolve("");
      if (!started) problem ||= "not-started";
      if (!problem || problem === "no-speech") return resolve(text);
      if (!text) return reject(new PhoneUnavailable(problem));
      reject(new Error("The phone stopped listening too early. Check the text, or say it again."));
    };
    const cancel = () => {
      recognition.abort();
      settle();
    };
    const finish = () => {
      recognition.stop();
      clearTimeout(timer);
      timer = setTimeout(cancel, PATIENCE);
    };

    signal.addEventListener("abort", cancel);
    recognition.addEventListener("start", () => {
      started = true;
      clearTimeout(timer);
      onStart(finish);
    });
    recognition.addEventListener("result", (event) => {
      text = Array.from((event as ResultEvent).results, (r) => r[0]!.transcript.trim())
        .filter(Boolean)
        .join(" ");
      if (!signal.aborted) onText?.(text);
    });
    recognition.addEventListener("error", (event) => (problem = (event as ErrorEvent).error));
    recognition.addEventListener("end", settle);
    if (allowed) timer = setTimeout(cancel, PATIENCE);
    recognition.start();
  });
}
