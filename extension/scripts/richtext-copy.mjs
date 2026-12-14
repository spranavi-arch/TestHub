// The rich text rules (steps, preconditions, comments) are shared with the web app. The extension
// keeps a copy, so it builds on its own (as in Dockerfile.prod); when the web app is next to it, the
// copy must match, or the build stops.
import { existsSync, readFileSync } from "node:fs";

const read = (path) => readFileSync(path, "utf8").split("\r\n").join("\n");

export function checkRichTextCopy() {
  const web = "../web/src/richtext.css";
  if (existsSync(web) && read(web) !== read("src/richtext.css")) {
    throw new Error("extension/src/richtext.css differs from web/src/richtext.css: copy the web file over.");
  }
}
