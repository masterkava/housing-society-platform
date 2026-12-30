import { colours } from "@hsp/design-tokens";

import type { View } from "../services/view";
import { FONT, fitted } from "./text";

/** How the tabs at the bottom look for residents and for guards. */
export const tabLook = (view: View, size: number) =>
  ({
    headerShown: false,
    tabBarActiveTintColor: colours.brick,
    tabBarInactiveTintColor: view.large ? colours.ink : colours.quiet,
    tabBarLabelStyle: { fontFamily: FONT.strong, fontSize: size, ...fitted({ fontFamily: FONT.strong, fontSize: size }, view, "") },
    tabBarStyle: { minHeight: view.large ? 76 : 62 + (size - 13) * 6, paddingTop: size - 7 },
    tabBarBadgeStyle: { backgroundColor: colours.brick, color: "#fff", fontFamily: FONT.strong },
  }) as const;
