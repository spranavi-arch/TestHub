// Packs dist/ into testhub-extension-<version>.zip (and a copy without the version, which the
// web app offers for download). Usage: npm run build && npm run zip [-- <output folder>]
import { readFile, readdir, writeFile, mkdir } from "node:fs/promises";
import { join, relative } from "node:path";
import JSZip from "jszip";

const dist = new URL("../dist/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const out = process.argv[2] ?? new URL("../", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const { version } = JSON.parse(await readFile(join(dist, "manifest.json"), "utf8"));

async function* files(dir) {
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) yield* files(path);
    else yield path;
  }
}

const zip = new JSZip();
for await (const path of files(dist)) zip.file(relative(dist, path).replaceAll("\\", "/"), await readFile(path));
const bytes = await zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE" });
await mkdir(out, { recursive: true });
await writeFile(join(out, `testhub-extension-${version}.zip`), bytes);
await writeFile(join(out, "testhub-extension.zip"), bytes);
// What TestHub offers, for the panel's "new version" check (GET /api/v1/extension/latest).
const { build } = JSON.parse(await readFile(join(dist, "build.json"), "utf8"));
await writeFile(join(out, "version.json"), JSON.stringify({ version, build }));
console.log(`Wrote testhub-extension-${version}.zip (${bytes.length} bytes, build ${build}) and version.json to ${out}`);
