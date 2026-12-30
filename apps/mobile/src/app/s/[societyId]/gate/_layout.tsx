import { colours } from "@hsp/design-tokens";
import { Tabs } from "expo-router/js-tabs";

import { TabIcon } from "../../../../components/tab-icon";
import { FONT } from "../../../../components/ui";
import { GatePlace } from "../../../../features/gate";
import { m } from "../../../../i18n";

/** For whoever works at the gate. It has tabs of its own, and nothing of anybody's home. */
export default function GateTabs() {
  return (
    <GatePlace>
      <Tabs
        screenOptions={{
          headerShown: false,
          tabBarActiveTintColor: colours.brick,
          tabBarInactiveTintColor: colours.quiet,
          tabBarLabelStyle: { fontFamily: FONT.strong, fontSize: 14 },
          tabBarStyle: { minHeight: 68, paddingTop: 8 },
        }}
      >
        {(["now", "expected", "inside", "more"] as const).map((name) => (
          <Tabs.Screen
            key={name}
            name={name}
            options={{
              title: m.gate.tabs[name],
              tabBarIcon: ({ color }) => <TabIcon name={name} color={String(color)} />,
            }}
          />
        ))}
      </Tabs>
    </GatePlace>
  );
}
