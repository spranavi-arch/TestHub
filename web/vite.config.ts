import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In Docker the API is reachable as http://api:8000; on the host as http://localhost:8000.
const apiTarget = globalThis.process?.env?.API_PROXY_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: true,
    port: 5173,
    strictPort: true,
    // Bind mounts on Windows don't deliver file events reliably; poll instead.
    watch: { usePolling: true, interval: 300 },
    // Same-origin API calls: cookies just work, no CORS in the browser.
    proxy: { "/api": { target: apiTarget } },
  },
});
