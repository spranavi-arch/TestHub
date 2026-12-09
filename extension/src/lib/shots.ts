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
