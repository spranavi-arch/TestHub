// A fingerprint of everything that goes into the extension: the code, the page, the manifest and
// icons, the exact dependencies and the built-in address. Same inputs, same id; any change to the
// extension's code gives a new one, so the panel can tell that TestHub offers a different build.
import { createHash } from "node:crypto";
import { readFile, readdir } from "node:fs/promises";
import { join, relative } from "node:path";

const INPUTS = ["src", "public", "sidepanel.html", "package-lock.json", "vite.config.ts", "tsconfig.json"];

async function* files(path) {
  let entries;
  try {
    entries = await readdir(path, { withFileTypes: true });
  } catch {
    yield path; // a file, not a folder
    return;
  }
  for (const entry of entries) yield* files(join(path, entry.name));
}

/** @param {string} root the extension folder  @param {string} server the built-in address */
export async function buildId(root, server) {
  const paths = [];
  for (const input of INPUTS) for await (const path of files(join(root, input))) paths.push(path);
  paths.sort();
  const hash = createHash("sha256").update(`server:${server}\n`);
  for (const path of paths) {
    hash.update(`${relative(root, path).replaceAll("\\", "/")}\n`);
    // Line endings don't change the code: a Windows checkout and a Linux build agree.
    const bytes = await readFile(path);
    hash.update(/\.(png|ico)$/.test(path) ? bytes : bytes.toString("utf8").replaceAll("\r\n", "\n"));
  }
  return hash.digest("hex").slice(0, 12);
}
