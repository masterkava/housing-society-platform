import { useSocietyId } from "@hsp/society-client";
import { useRouter } from "expo-router";
import { View } from "react-native";

import { LinkButton } from "../components/ui";
import { m } from "../i18n";

/** Back to where somebody came from, or to a tab if they came by a link. */
export function Back({ to }: { to: "home" | "visitors" | "dues" | "notices" | "society" | "complaints" | "me" }) {
  const router = useRouter();
  const societyId = useSocietyId();
  return (
    <View style={{ alignSelf: "flex-start" }}>
      <LinkButton
        title={`‹ ${m.common.back}`}
        label={m.common.back}
        onPress={() =>
          router.canGoBack()
            ? router.back()
            : router.replace({ pathname: `/s/[societyId]/${to}`, params: { societyId } })
        }
      />
    </View>
  );
}
