import { Fragment, type ReactElement } from "react";

import { useView } from "../services/view";

/** The navigation keeps screens alive behind the one on top. In a new language each begins again. */
export function Fresh({ children }: { children: ReactElement }) {
  return <Fragment key={useView().language}>{children}</Fragment>;
}
