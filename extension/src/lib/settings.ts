// What the extension remembers between sessions (chrome.storage.local): the last project.
// Tokens are kept by auth.ts.

/** The TestHub this build belongs to, fixed when it is built (see vite.config.ts). */
export const SERVER: string = __TESTHUB_URL__;

export interface Saved {
  projectId?: string;
}

export async function loadSaved(): Promise<Saved> {
  return (await chrome.storage.local.get(["projectId"])) as Saved;
}

export async function save(values: Saved): Promise<void> {
  await chrome.storage.local.set(values);
}
