import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

import { colours } from "../src/index";

test("the web apps use the same colours", () => {
  const css = readFileSync(new URL("../../ui-web/src/styles.css", import.meta.url), "utf8");
  const root = /:root \{([^}]*)\}/.exec(css)![1]!;
  const used = Object.fromEntries([...root.matchAll(/--([\w-]+): (#\w+);/g)].map(([, name, value]) => [name, value]));
  expect(used).toEqual(colours);
});
