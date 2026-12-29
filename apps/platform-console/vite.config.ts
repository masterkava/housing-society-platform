import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const policy = [
  "default-src 'self'",
  // The company identity provider is another origin.
  "connect-src 'self' https:",
  "style-src 'self' 'unsafe-inline'",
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
    port: 5174,
    strictPort: true,
    // The console and its API share one origin, here and in production.
    proxy: { "/platform/": "http://127.0.0.1:8001", "/local/": "http://127.0.0.1:8001" },
  },
  test: { environment: "jsdom", globals: true, setupFiles: "./test/setup.ts" },
});
