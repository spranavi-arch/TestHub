import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

import { buildId } from "./scripts/build-id.mjs";
import { checkRichTextCopy } from "./scripts/richtext-copy.mjs";

// The TestHub address is built in, so testers never type it. It comes from the repo's .env (or the
// shell, which wins), first found of:
//   TESTHUB_URL  only for the extension, e.g. a local build that talks to production
//   WEB_URL      the address of this TestHub, which the web app and API already use
//   http://localhost:5173
// Changing it needs a rebuild, and a reload of the extension in chrome://extensions.
function serverAddress(mode: string): string {
  const env = loadEnv(mode, "..", ["TESTHUB_URL", "WEB_URL"]);
  const value = (env.TESTHUB_URL || env.WEB_URL || "http://localhost:5173").trim();
  try {
    return new URL(value).origin;
  } catch {
    throw new Error(`TESTHUB_URL / WEB_URL is not a web address: "${value}"`);
  }
}

// Two entries: the side panel page and the background service worker (a fixed file name, because
// manifest.json points at it). public/ (manifest and icons) is copied as is. Paths are relative to
// extension/, where every build runs.
//
// __BUILD_ID__ fingerprints this build. dist/build.json carries it to `npm run zip`, which writes
// it into version.json next to the zip; the panel compares the two and asks people to update.
export default defineConfig(async ({ mode }) => {
  checkRichTextCopy();
  const server = serverAddress(mode);
  const build = await buildId(".", server);
  console.log(`TestHub extension -> ${server} (build ${build})`);
  return {
    plugins: [
      react(),
      tailwindcss(),
      {
        name: "build-info",
        generateBundle() {
          this.emitFile({ type: "asset", fileName: "build.json", source: JSON.stringify({ build }) });
        },
      },
    ],
    base: "./",
    define: { __TESTHUB_URL__: JSON.stringify(server), __BUILD_ID__: JSON.stringify(build) },
    build: {
      outDir: "dist",
      emptyOutDir: true,
      rollupOptions: {
        input: { sidepanel: "sidepanel.html", background: "src/background.ts" },
        output: {
          entryFileNames: (chunk: { name: string }) => (chunk.name === "background" ? "background.js" : "assets/[name]-[hash].js"),
        },
      },
    },
  };
});
