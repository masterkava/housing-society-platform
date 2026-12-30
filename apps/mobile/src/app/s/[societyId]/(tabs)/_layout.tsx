import { Tabs } from "expo-router/js-tabs";

import { Fresh } from "../../../../components/fresh";
import { TabIcon } from "../../../../components/tab-icon";
import { tabLook } from "../../../../components/tab-look";
import { useUnreadBills } from "../../../../features/bill-news";
import { useUnreadNotices } from "../../../../features/notices";
import { m } from "../../../../i18n";
import { useView } from "../../../../services/view";

export default function ResidentTabs() {
  const unread: Record<string, number> = { society: useUnreadNotices(), dues: useUnreadBills() };
  const view = useView();
  return (
    <Tabs
      screenLayout={({ children }) => <Fresh>{children}</Fresh>}
      screenOptions={tabLook(view, 13)}
    >
      {(["home", "visitors", "dues", "society"] as const).map((name) => (
        <Tabs.Screen
          key={name}
          name={name}
          options={{
            title: m.tabs[name],
            tabBarIcon: ({ color }) => <TabIcon name={name} color={String(color)} />,
            ...(unread[name] ? { tabBarBadge: unread[name] } : {}),
          }}
        />
      ))}
    </Tabs>
  );
}
