import { colours, radius, touch } from "@hsp/design-tokens";
import { ApiError } from "@hsp/domain";
import { type ReactNode, useState } from "react";
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  type TextInputProps,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { m } from "../i18n";
import { useView } from "../services/view";
import { FONT, Text, TextInput } from "./text";

export { FONT, Text };

export function Screen({ children, refresh }: { children: ReactNode; refresh?: ReactNode }) {
  return (
    <SafeAreaView style={s.screen} edges={["top", "left", "right"]}>
      <ScrollView contentContainerStyle={s.page} keyboardShouldPersistTaps="handled">
        {refresh}
        {children}
      </ScrollView>
    </SafeAreaView>
  );
}

export const Title = ({ children }: { children: ReactNode }) => (
  <Text role="heading" aria-level={1} style={s.title}>
    {children}
  </Text>
);
export const Heading = ({ children }: { children: ReactNode }) => (
  <Text role="heading" aria-level={2} style={s.heading}>
    {children}
  </Text>
);
export const Strong = ({ children }: { children: ReactNode }) => <Text style={s.strong}>{children}</Text>;
export const Words = ({ children }: { children: ReactNode }) => <Text style={s.words}>{children}</Text>;
export const Quiet = ({ children }: { children: ReactNode }) => <Text style={s.quiet}>{children}</Text>;

export const Card = ({ children }: { children: ReactNode }) => <View style={s.card}>{children}</View>;

/** A line of a list: what it is, something quiet below, and perhaps something to do. */
export function Line(props: { title: ReactNode; below?: ReactNode; end?: ReactNode; first?: boolean }) {
  const { large } = useView();
  return (
    <View style={[s.line, large && s.wrap, props.first && s.first]}>
      <View style={large ? s.most : s.grow}>
        {typeof props.title === "string" ? <Strong>{props.title}</Strong> : props.title}
        {props.below ? <Quiet>{props.below}</Quiet> : null}
      </View>
      {props.end}
    </View>
  );
}

/** A line that opens something. All of it can be touched. */
export function LinkLine(props: Parameters<typeof Line>[0] & { label: string; onPress: () => void }) {
  const { label, onPress, ...line } = props;
  return (
    <Pressable role="link" aria-label={label} onPress={onPress} style={({ pressed }) => pressed && s.pressed}>
      <Line {...line} />
    </Pressable>
  );
}

/** Plain text in a line: the name of an entry, or the amount at its end. */
export const Entry = ({ children, strong = false }: { children: ReactNode; strong?: boolean }) => (
  <Text style={[s.entry, strong && s.entryStrong]}>{children}</Text>
);

/** The one figure that a screen is about. */
export const Figure = ({ children }: { children: ReactNode }) => <Text style={s.figure}>{children}</Text>;

export function Button(props: {
  title: string;
  onPress: () => void;
  look?: "main" | "plain" | "danger";
  busy?: boolean;
  label?: string;
  /** For the gate, where people tap while they look at somebody else. */
  big?: boolean;
}) {
  const look = props.look ?? "plain";
  return (
    <Pressable
      role="button"
      aria-label={props.label ?? props.title}
      aria-busy={props.busy ?? false}
      disabled={props.busy ?? false}
      onPress={props.onPress}
      style={({ pressed }) => [
        s.button,
        props.big && s.big,
        look === "main" && s.main, (pressed || props.busy) && s.pressed,
      ]}
    >
      {props.busy ? (
        <ActivityIndicator color={look === "main" ? "#fff" : colours.ink} />
      ) : (
        <Text style={[s.buttonText, props.big && s.bigText, look === "main" && s.mainText, look === "danger" && s.dangerText]}>
          {props.title}
        </Text>
      )}
    </Pressable>
  );
}

/** A quiet action at the end of a line, still large enough to touch. */
export function LinkButton(props: { title: string; label?: string; onPress: () => void }) {
  return (
    <Pressable
      role="button"
      aria-label={props.label ?? props.title}
      onPress={props.onPress}
      style={({ pressed }) => [s.link, pressed && s.pressed]}
    >
      <Text style={s.linkText}>{props.title}</Text>
    </Pressable>
  );
}

const TONES = {
  plain: [colours.line, colours.ink],
  blue: [colours["blue-soft"], colours.blue],
  good: [colours["good-soft"], colours.good],
  warn: [colours["warn-soft"], colours.warn],
  bad: [colours["bad-soft"], colours.bad],
} as const;

export function Badge({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  const [backgroundColor, color] = TONES[tone];
  return (
    <View style={[s.badge, { backgroundColor }]}>
      <Text style={[s.badgeText, { color }]}>{children}</Text>
    </View>
  );
}

export const Plate = ({ children }: { children: ReactNode }) => (
  <View style={s.plate}>
    <Text style={s.plateText}>{children}</Text>
  </View>
);

export const Loading = () => (
  <View style={s.loading} role="status" aria-label={m.common.loading}>
    <ActivityIndicator color={colours.brick} size="large" />
  </View>
);

export function Notice({ tone, children }: { tone: "bad" | "warn"; children: ReactNode }) {
  const [backgroundColor, color] = TONES[tone];
  return (
    <View role="alert" style={[s.notice, { backgroundColor }]}>
      <Text style={[s.words, { color, marginBottom: 0 }]}>{children}</Text>
    </View>
  );
}

export function Failure({ error, retry }: { error: Error | null; retry?: () => void }) {
  if (!error) return null;
  const known = error instanceof ApiError ? error : new ApiError();
  return (
    <>
      <Notice tone="bad">
        {m.errors[known.code] ?? m.errors.unknown}
        {known.requestId && known.code === "unknown" ? `\n${m.common.reference}: ${known.requestId}` : ""}
      </Notice>
      {retry && <Button title={m.common.retry} onPress={retry} />}
    </>
  );
}

// Forms

/** What the server says about one part of a form. */
export const FieldError = ({ code }: { code: string }) => (
  <Text style={s.error}>{m.fields[code] ?? m.fields.other}</Text>
);

function Labelled(props: {
  label: string | null;
  help?: string | undefined;
  error?: string | undefined;
  children: ReactNode;
}) {
  return (
    <View style={s.field}>
      {props.label && <Text style={s.label}>{props.label}</Text>}
      {props.children}
      {props.error && <FieldError code={props.error} />}
      {props.help && <Quiet>{props.help}</Quiet>}
    </View>
  );
}

export function Field({
  label,
  help,
  error,
  ...rest
}: { label: string; help?: string | undefined; error?: string | undefined } & TextInputProps) {
  const [focused, setFocused] = useState(false);
  return (
    <Labelled label={label} help={help} error={error}>
      <TextInput
        aria-label={label}
        maxLength={200}
        placeholderTextColor={colours.quiet}
        {...rest}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        style={[s.input, Boolean(rest.multiline) && s.tall, focused && s.focused, Boolean(error) && s.wrong]}
      />
    </Labelled>
  );
}

/** Typed as everybody in India writes a date. It gives "2026-12-31", or what is there so far. */
export function DayField(props: {
  label: string;
  value: string;
  change: (day: string) => void;
  error?: string | undefined;
}) {
  const [text, setText] = useState(shown(props.value));
  return (
    <Field
      label={props.label}
      error={props.error}
      inputMode="numeric"
      placeholder={m.common.day}
      maxLength={10}
      value={text}
      onChangeText={(typed) => {
        const digits = typed.replace(/\D/g, "").slice(0, 8);
        const parts = [digits.slice(0, 2), digits.slice(2, 4), digits.slice(4)].filter(Boolean);
        setText(parts.join("/"));
        props.change(digits.length === 8 ? `${parts[2]}-${parts[1]}-${parts[0]}` : digits);
      }}
    />
  );
}

const shown = (day: string) => (/^\d{4}-\d\d-\d\d$/.test(day) ? day.split("-").reverse().join("/") : day);

/** A few options, all visible. */
export function Choice<T extends string>(props: {
  label: string;
  options: Partial<Record<T, string>>;
  /** Empty as long as nothing is chosen. */
  value: T | "";
  change: (value: T) => void;
  /** Where a heading right above says the same. */
  hidden?: boolean;
  error?: string | undefined;
}) {
  return (
    <Labelled label={props.hidden ? null : props.label} error={props.error}>
      <View role="radiogroup" aria-label={props.label} style={s.options}>
        {(Object.entries(props.options) as [T, string][]).map(([value, text]) => (
          <Pressable
            key={value}
            role="radio"
            aria-checked={value === props.value}
            aria-label={text}
            onPress={() => props.change(value)}
            style={[s.option, value === props.value && s.chosen]}
          >
            <Text style={[s.optionText, value === props.value && s.mainText]}>{text}</Text>
          </Pressable>
        ))}
      </View>
    </Labelled>
  );
}

/** How many people. */
export function Count(props: {
  label: string;
  value: number;
  most?: number;
  change: (value: number) => void;
  fewer: string;
  more: string;
}) {
  const { value, most = 50 } = props;
  const step = (title: string, label: string, next: number) => (
    <Pressable
      role="button"
      aria-label={label}
      aria-disabled={next < 1 || next > most}
      disabled={next < 1 || next > most}
      onPress={() => props.change(next)}
      style={({ pressed }) => [s.step, (pressed || next < 1 || next > most) && s.pressed]}
    >
      <Text style={s.stepText}>{title}</Text>
    </Pressable>
  );
  return (
    <Labelled label={props.label}>
      <View style={s.count}>
        {step("−", props.fewer, value - 1)}
        <Text aria-live="polite" style={s.counted}>
          {value}
        </Text>
        {step("+", props.more, value + 1)}
      </View>
    </Labelled>
  );
}

/** A form that comes up from below. */
export function Sheet({
  title,
  close,
  closing = m.common.cancel,
  children,
}: {
  title: string;
  close: () => void;
  /** What the button at the end says, where nothing is cancelled by it. */
  closing?: string;
  children: ReactNode;
}) {
  return (
    <Modal transparent animationType="slide" onRequestClose={close} aria-label={title}>
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : "height"} style={s.behind}>
        <SafeAreaView edges={["bottom"]} style={s.sheet}>
          <ScrollView contentContainerStyle={s.sheetPage} keyboardShouldPersistTaps="handled">
            <Heading>{title}</Heading>
            {children}
            <Button title={closing} onPress={close} />
          </ScrollView>
        </SafeAreaView>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colours.ground },
  page: { padding: 16, paddingBottom: 40, gap: 14, maxWidth: 640, width: "100%", alignSelf: "center" },
  title: { fontFamily: FONT.heavy, fontSize: 30, lineHeight: 34, letterSpacing: -0.4, color: colours.ink },
  heading: { fontFamily: FONT.heavy, fontSize: 19, lineHeight: 24, color: colours.ink, marginBottom: 6 },
  strong: { fontFamily: FONT.strong, fontSize: 17, lineHeight: 23, color: colours.ink },
  words: { fontFamily: FONT.plain, fontSize: 16, lineHeight: 23, color: colours.ink, marginBottom: 8 },
  quiet: { fontFamily: FONT.plain, fontSize: 14, lineHeight: 20, color: colours.quiet },
  card: { backgroundColor: colours.panel, borderRadius: radius.panel, padding: 18 },
  line: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    minHeight: touch,
    paddingVertical: 8,
    borderTopWidth: 1,
    borderTopColor: colours.line,
  },
  first: { borderTopWidth: 0 },
  grow: { flex: 1 },
  // With larger text, what stands at the end goes below if there is no room beside it.
  wrap: { flexWrap: "wrap", rowGap: 4 },
  most: { flexGrow: 1, flexShrink: 1, flexBasis: "60%" },
  button: {
    minHeight: touch,
    marginTop: 10,
    paddingHorizontal: 18,
    paddingVertical: 10,
    borderRadius: radius.control,
    borderWidth: 1,
    borderColor: colours.line,
    backgroundColor: colours.panel,
    alignItems: "center",
    justifyContent: "center",
  },
  big: { minHeight: 64 },
  bigText: { fontSize: 19 },
  main: { backgroundColor: colours.brick, borderColor: colours.brick },
  pressed: { opacity: 0.6 },
  buttonText: { fontFamily: FONT.strong, fontSize: 16, color: colours.ink, textAlign: "center" },
  mainText: { color: "#fff" },
  dangerText: { color: colours.bad },
  entry: { fontFamily: FONT.plain, fontSize: 17, lineHeight: 23, color: colours.ink },
  entryStrong: { fontFamily: FONT.heavy },
  figure: {
    fontFamily: FONT.heavy,
    fontSize: 40,
    lineHeight: 46,
    letterSpacing: -0.8,
    color: colours.ink,
    marginBottom: 4,
  },
  link: { minHeight: touch, minWidth: touch, alignItems: "flex-end", justifyContent: "center" },
  linkText: {
    fontFamily: FONT.strong,
    fontSize: 15,
    color: colours["brick-dark"],
    textDecorationLine: "underline",
  },
  badge: { alignSelf: "flex-start", borderRadius: 99, paddingHorizontal: 11, paddingVertical: 3 },
  badgeText: { fontFamily: FONT.strong, fontSize: 14 },
  plate: {
    alignSelf: "flex-start",
    borderWidth: 1,
    borderColor: colours.ink,
    borderRadius: 5,
    paddingHorizontal: 9,
    paddingVertical: 2,
  },
  plateText: { fontFamily: FONT.strong, fontSize: 16, color: colours.ink },
  loading: { padding: 48, alignItems: "center" },
  notice: { borderRadius: radius.control, padding: 14 },
  field: { marginTop: 12 },
  label: { fontFamily: FONT.strong, fontSize: 16, color: colours.ink, marginBottom: 6 },
  input: {
    minHeight: touch,
    borderWidth: 1,
    borderColor: "#8d847d",
    borderRadius: radius.control,
    backgroundColor: "#fff",
    paddingHorizontal: 12,
    fontFamily: FONT.plain,
    fontSize: 17,
    color: colours.ink,
  },
  tall: { minHeight: 96, paddingVertical: 10, textAlignVertical: "top" },
  focused: { borderColor: colours.blue, borderWidth: 2, paddingHorizontal: 11 },
  wrong: { borderColor: colours.bad, borderWidth: 2, paddingHorizontal: 11 },
  error: { fontFamily: FONT.strong, fontSize: 14, color: colours.bad, marginTop: 4 },
  options: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  option: {
    minHeight: touch,
    paddingHorizontal: 16,
    borderRadius: radius.control,
    borderWidth: 1,
    borderColor: "#8d847d",
    justifyContent: "center",
    backgroundColor: "#fff",
  },
  chosen: { backgroundColor: colours.brick, borderColor: colours.brick },
  optionText: { fontFamily: FONT.strong, fontSize: 15, color: colours.ink },
  count: { flexDirection: "row", alignItems: "center", gap: 8 },
  step: {
    width: 56,
    height: touch,
    borderRadius: radius.control,
    borderWidth: 1,
    borderColor: "#8d847d",
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "#fff",
  },
  stepText: { fontFamily: FONT.strong, fontSize: 24, color: colours.ink },
  counted: { fontFamily: FONT.heavy, fontSize: 22, minWidth: 44, textAlign: "center", color: colours.ink },
  behind: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(29,26,24,0.55)" },
  sheet: {
    maxHeight: "92%",
    backgroundColor: colours.panel,
    borderTopLeftRadius: 18,
    borderTopRightRadius: 18,
    width: "100%",
    maxWidth: 640,
    alignSelf: "center",
  },
  sheetPage: { padding: 20, paddingBottom: 28 },
});
