// Screenshots and files waiting to be saved with a result: attached or pasted by the tester.

export interface Shot {
  id: string;
  file: File;
  url: string; // object URL for the thumbnail
}

export function toShot(blob: Blob, name: string): Shot {
  const file = new File([blob], name, { type: blob.type || "image/png" });
  return { id: crypto.randomUUID(), file, url: URL.createObjectURL(file) };
}

const MAX_SIDE = 3840; // larger screens are scaled down, so the picture stays well under the upload limit

/** Asks Chrome to share a tab, window or screen (its own picker), grabs one frame and stops sharing
 * straight away. Null when the tester cancels the picker. Needs no extension permission. */
export async function captureScreen(): Promise<Blob | null> {
  if (!navigator.mediaDevices?.getDisplayMedia) throw new Error("This browser can't take screenshots here. Paste or attach one instead.");
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
  } catch (e) {
    const err = e as DOMException;
    console.warn("getDisplayMedia failed:", err.name, err.message);
    // Cancelling the picker is "Permission denied"; a block by Chrome policy or Windows says "system".
    if (err.name === "NotAllowedError" && !/system/i.test(err.message)) return null;
    if (err.name === "AbortError") return null;
    throw new Error(
      err.name === "NotAllowedError"
        ? "Screen sharing is blocked by Chrome or Windows settings, so no screenshot was taken. Paste or attach one instead."
        : "The screenshot couldn't be taken. Paste or attach one instead.",
    );
  }
  try {
    const video = document.createElement("video");
    video.muted = true;
    video.srcObject = stream;
    await video.play();
    // Give the shared surface a moment to draw its first real frame (Chrome's sharing bar settles).
    await new Promise((r) => setTimeout(r, 250));
    const scale = Math.min(1, MAX_SIDE / Math.max(video.videoWidth, video.videoHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
    video.srcObject = null;
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("The screenshot couldn't be taken."))), "image/png"),
    );
  } finally {
    for (const track of stream.getTracks()) track.stop();
  }
}

/** A file name for a screenshot: screenshot-2026-12-09-14-05-33.png (local time). */
export function screenshotName(when = new Date()): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `screenshot-${when.getFullYear()}-${p(when.getMonth() + 1)}-${p(when.getDate())}-${p(when.getHours())}-${p(when.getMinutes())}-${p(when.getSeconds())}.png`;
}
