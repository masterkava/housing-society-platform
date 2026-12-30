import { colours } from "@hsp/design-tokens";
import { Switch, View } from "react-native";

import { Card, Choice, Heading, Line } from "../components/ui";
import { LANGUAGES, m } from "../i18n";
import { changeView, useView } from "../services/view";

/** Only the languages. It stands before the sign-in too, where nobody could read their way to it. */
export function LanguageChoice() {
  const { language } = useView();
  return (
    <Choice
      hidden
      label={m.view.language}
      options={LANGUAGES}
      value={language}
      change={(chosen) => changeView({ language: chosen })}
    />
  );
}

/** How the app looks on this phone. */
export function Preferences() {
  const { large } = useView();
  return (
    <Card>
      <Heading>{m.view.title}</Heading>
      <LanguageChoice />
      <View style={{ height: 12 }} />
      <Line
        title={m.view.large}
        below={m.view.largeHelp}
        end={
          <Switch
            aria-label={m.view.large}
            accessibilityLabel={m.view.large}
            value={large}
            onValueChange={() => changeView({ large: !large })}
            trackColor={{ true: colours.good, false: "#8d847d" }}
            thumbColor="#fff"
          />
        }
      />
    </Card>
  );
}
