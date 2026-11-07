import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// In development the Python backend runs on :18931 with DEV_NO_AUTH=1 (see README).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Names this build, so cached topic data from an older build (maybe another shape) is never read.
  define: { __BUILD_ID__: JSON.stringify(Date.now().toString(36)) },
  server: { port: 5173, proxy: { "/api": { target: "http://localhost:18931", changeOrigin: true } } },
  // `pnpm preview` serves the production build and proxies /api the same way (e.g. to a
  // port-forwarded backend in the cluster, for a preview with real data).
  preview: { port: 5174, proxy: { "/api": { target: "http://localhost:18931", changeOrigin: true } } },
  // assetsInlineLimit 0: no data: URLs, which the CSP (font-src 'self') would block.
  build: { target: "es2022", sourcemap: false, chunkSizeWarningLimit: 900, assetsInlineLimit: 0 },
});
