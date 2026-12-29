import type { Wording } from "@hsp/ui-web";

import { en } from "./en";

export const m = en;

export const words: Wording = { ...en.common, errors: en.errors, fields: en.fields };
