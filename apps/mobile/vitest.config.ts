import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const module_ = (name: string) => fileURLToPath(new URL(`node_modules/${name}`, import.meta.url));

// The screens run on react-native-web here. What only a phone has is replaced in `test/setup.ts`.
export default defineConfig({
  resolve: {
    mainFields: ["module", "main"],
    extensions: [".web.tsx", ".web.ts", ".web.js", ".tsx", ".ts", ".mjs", ".js", ".json"],
    alias: [
      { find: /^react-native$/, replacement: module_("react-native-web") },
      { find: /^react$/, replacement: module_("react") },
      { find: /^react\/(.*)$/, replacement: `${module_("react")}/$1` },
      { find: /^react-dom$/, replacement: module_("react-dom") },
      { find: /^react-dom\/(.*)$/, replacement: `${module_("react-dom")}/$1` },
      { find: /^@tanstack\/react-query$/, replacement: module_("@tanstack/react-query") },
    ],
  },
  define: { __DEV__: "true" },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./test/setup.ts",
    server: { deps: { inline: [/react-native/, /@tanstack/, /@testing-library/] } },
  },
});
