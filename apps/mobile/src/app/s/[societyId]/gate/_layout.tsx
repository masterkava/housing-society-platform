import { Tabs } from "expo-router/js-tabs";

import { Fresh } from "../../../../components/fresh";
import { TabIcon } from "../../../../components/tab-icon";
import { tabLook } from "../../../../components/tab-look";
import { GatePlace } from "../../../../features/gate";
import { m } from "../../../../i18n";
import { useView } from "../../../../services/view";

/** For whoever works at the gate. It has tabs of its own, and nothing of anybody's home. */
export default function GateTabs() {
  const view = useView();
  return (
    <GatePlace>
      <Tabs
        screenLayout={({ children }) => <Fresh>{children}</Fresh>}
        screenOptions={tabLook(view, 13)}
      >
        {(["now", "helpers", "expected", "inside", "more"] as const).map((name) => (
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
