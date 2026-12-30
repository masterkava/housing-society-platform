import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Files go straight to the storage, which is another site. Name it when you build, for example
// FILE_STORAGE_ORIGIN=https://files.example.com
const policy = [
  "default-src 'self'",
  `connect-src 'self' ${process.env.FILE_STORAGE_ORIGIN ?? ""}`.trim(),
  "style-src 'self' 'unsafe-inline'",
  `img-src 'self' data: ${process.env.FILE_STORAGE_ORIGIN ?? ""}`.trim(),
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
].join("; ");

export default defineConfig({
  plugins: [
    react(),
    {
      name: "content-security-policy",
      apply: "build",
      transformIndexHtml: () => [
        {
          tag: "meta",
          attrs: { "http-equiv": "Content-Security-Policy", content: policy },
          injectTo: "head-prepend",
        },
      ],
    },
  ],
  server: {
    port: 5173,
    strictPort: true,
    // The app and its API share one origin, here and in production.
    proxy: { "/api/": "http://127.0.0.1:8000" },
  },
  test: { environment: "jsdom", globals: true, setupFiles: "./test/setup.ts" },
});
