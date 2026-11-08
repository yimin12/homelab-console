import { cpSync, existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { createRequire } from "node:module";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// pdf.js data files for the 文件 page's PDF reader (widgets/reader/pdf-body.tsx): CMaps (CJK text without
// embedded fonts), the standard fonts, ICC profiles and the image decoders. They are copied into the build
// as dist/pdfjs/<version>/ so pdf.js fetches them same-origin (CSP default-src 'self'), never from a CDN.
function pdfjsAssets(): Plugin {
  const req = createRequire(import.meta.url);
  const root = dirname(req.resolve("pdfjs-dist/package.json"));
  const version = JSON.parse(readFileSync(join(root, "package.json"), "utf8")).version as string;
  let outDir = "dist";
  return {
    name: "pdfjs-assets",
    apply: "build",
    configResolved(c) { outDir = resolve(c.root, c.build.outDir); },
    closeBundle() {
      for (const d of ["cmaps", "standard_fonts", "iccs", "wasm"]) {
        const from = join(root, d);
        if (existsSync(from)) cpSync(from, join(outDir, "pdfjs", version, d), { recursive: true });
      }
    },
  };
}

// In development the Python backend runs on :18931 with DEV_NO_AUTH=1 (see README).
export default defineConfig({
  plugins: [react(), tailwindcss(), pdfjsAssets()],
  // Names this build, so cached topic data from an older build (maybe another shape) is never read.
  define: { __BUILD_ID__: JSON.stringify(Date.now().toString(36)) },
  server: { port: 5173, proxy: { "/api": { target: "http://localhost:18931", changeOrigin: true } } },
  // `pnpm preview` serves the production build and proxies /api the same way (e.g. to a
  // port-forwarded backend in the cluster, for a preview with real data).
  preview: { port: 5174, proxy: { "/api": { target: "http://localhost:18931", changeOrigin: true } } },
  // assetsInlineLimit 0: no data: URLs, which the CSP (font-src 'self') would block.
  build: { target: "es2022", sourcemap: false, chunkSizeWarningLimit: 900, assetsInlineLimit: 0 },
});
