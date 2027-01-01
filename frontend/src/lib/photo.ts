import { upload, type Conversation } from "./api.ts";
import { app, type Attachment } from "./app.svelte.ts";
import { downloadUrl, isImage } from "./format.ts";

/** A picture to ask about. It gets its `id` when it is uploaded, and needs its `file` until then. */
export type Photo = Attachment & { preview: string; file?: File };

/** Enough to read a page of small print. Models scale larger pictures down themselves. */
const MAX_SIDE = 2048;

const language = new Intl.DisplayNames(["en"], { type: "language" }).of(navigator.language.split("-")[0]);
/** They are sent as they are, and then name the entry in the history. */
export const SUGGESTIONS = [
  "What is this?",
  "Write down the text",
  "What do I have to do?",
  `Translate this into ${language}`,
];

/** The models that can look at pictures. */
export const canSee = () => app.config?.models.filter((m) => m.vision) ?? [];

/** Opens the camera, or the pictures on this device. Without a camera app, both open the pictures. */
export function pickPhoto(camera: boolean, done: (photo: Photo) => unknown) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "image/*";
  if (camera) input.setAttribute("capture", "environment");
  input.hidden = true;
  input.onchange = () => {
    input.remove();
    const [file] = input.files ?? [];
    if (file) app.act(async () => done(await prepare(file)));
  };
  input.oncancel = () => input.remove();
  document.body.append(input); // Some browsers report nothing from an input outside the page.
  input.click();
}

/** Scales a size down so that it fits, and never up. */
export function fit(width: number, height: number, side = MAX_SIDE) {
  const scale = Math.min(1, side / Math.max(width, height));
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

/**
 * Draws the picture again as a smaller JPEG. Photos from a phone are often too large for the model otherwise, and the
 * place where they were taken is left out this way.
 */
async function prepare(file: File): Promise<Photo> {
  const picture = await createImageBitmap(file).catch(() => {
    throw new Error("This picture can't be opened here. Please try a JPEG or PNG.");
  });
  const canvas = document.createElement("canvas");
  const { width, height } = Object.assign(canvas, fit(picture.width, picture.height));
  const context = canvas.getContext("2d")!;
  context.fillStyle = "white"; // Behind transparent parts, which a JPEG can't have.
  context.fillRect(0, 0, width, height);
  context.drawImage(picture, 0, 0, width, height);
  picture.close();
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
  if (!blob) throw new Error("This picture can't be opened here.");
  const name = photoName(new Date());
  return {
    key: name,
    name,
    mime: blob.type,
    progress: 0,
    preview: URL.createObjectURL(blob),
    file: new File([blob], name, { type: blob.type }),
  };
}

export function photoName(at: Date) {
  const two = (n: number) => String(n).padStart(2, "0");
  const date = [at.getFullYear(), two(at.getMonth() + 1), two(at.getDate())].join("-");
  return `Photo ${date} ${[at.getHours(), at.getMinutes(), at.getSeconds()].map(two).join(".")}.jpg`;
}

/** Uploads it, unless that has happened before. */
export async function store(photo: Photo): Promise<Photo> {
  if (photo.id) return photo;
  const { id, mime } = await upload(photo.file!, () => {});
  return { ...photo, id, mime, progress: 1, file: undefined };
}

/** The picture that a quick prompt was about, if there was one. */
export function sent(conversation?: Conversation): Photo | null {
  const block = conversation?.messages[0]?.blocks.find((b) => b.type === "file" && isImage(b.mime));
  if (block?.type !== "file") return null;
  const { file_id: id, name, mime } = block;
  return { key: id, id, name, mime, progress: 1, preview: downloadUrl(id) };
}
