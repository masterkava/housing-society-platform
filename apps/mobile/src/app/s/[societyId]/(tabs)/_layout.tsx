import { colours } from "@hsp/design-tokens";
import { Tabs } from "expo-router/js-tabs";

import { TabIcon } from "../../../../components/tab-icon";
import { FONT } from "../../../../components/ui";
import { useUnreadBills } from "../../../../features/bill-news";
import { useUnreadNotices } from "../../../../features/notices";
import { m } from "../../../../i18n";

export default function ResidentTabs() {
  const unread: Record<string, number> = { notices: useUnreadNotices(), dues: useUnreadBills() };
  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: colours.brick,
        tabBarInactiveTintColor: colours.quiet,
        tabBarLabelStyle: { fontFamily: FONT.strong, fontSize: 13 },
        tabBarStyle: { minHeight: 62, paddingTop: 6 },
      }}
    >
      {(["home", "visitors", "dues", "notices", "society", "me"] as const).map((name) => (
        <Tabs.Screen
          key={name}
          name={name}
          options={{
            title: m.tabs[name],
            tabBarIcon: ({ color }) => <TabIcon name={name} color={String(color)} />,
            ...(unread[name] ? { tabBarBadge: unread[name] } : {}),
            tabBarBadgeStyle: { backgroundColor: colours.brick, color: "#fff", fontFamily: FONT.strong },
          }}
        />
      ))}
    </Tabs>
  );
}
