import { colours } from "@hsp/design-tokens";
import { Children } from "react";
import {
  Text as Plain,
  TextInput as PlainInput,
  type TextInputProps,
  type TextProps,
  type TextStyle,
  StyleSheet,
} from "react-native";

import { useView, type View } from "../services/view";

export const FONT = {
  plain: "SchibstedGrotesk_400Regular",
  strong: "SchibstedGrotesk_600SemiBold",
  heavy: "SchibstedGrotesk_700Bold",
} as const;

/** The other font has no Devanagari letters. This one has both, so a line with a flat number looks whole. */
const DEVANAGARI: Record<string, string> = {
  [FONT.plain]: "NotoSansDevanagari_400Regular",
  [FONT.strong]: "NotoSansDevanagari_600SemiBold",
  [FONT.heavy]: "NotoSansDevanagari_700Bold",
};
const inDevanagari = (text: unknown) => typeof text === "string" && /[\u0900-\u097F]/.test(text);

/** Small text grows most. A title is large already, and has to fit. */
const grown = (size: number) => Math.round(size * (size <= 20 ? 1.3 : 1.15));

/** What a style becomes in this language and size. The size that the phone itself is set to comes on top. */
export function fitted(style: TextStyle, { language, large }: View, content?: unknown): TextStyle {
  const other = language !== "en" || inDevanagari(content);
  const { fontSize, lineHeight, fontFamily, letterSpacing, color } = style;
  const fit: { -readonly [name in keyof TextStyle]: TextStyle[name] } = {};
  if (large && fontSize) fit.fontSize = grown(fontSize);
  if (lineHeight && fontSize && (large || other)) {
    const size = fit.fontSize ?? fontSize;
    // Its signs stand above and below the line.
    fit.lineHeight = Math.round(size * Math.max(lineHeight / fontSize, other ? 1.45 : 0));
  }
  if (other && fontFamily) fit.fontFamily = DEVANAGARI[fontFamily] ?? fontFamily;
  // The line above the letters must not break.
  if (other && letterSpacing) fit.letterSpacing = 0;
  if (large && color === colours.quiet) fit.color = colours.ink;
  return fit;
}

/** Use these two instead of those of React Native, or a text stays small and in the wrong font. */
export function Text({ style, ...rest }: TextProps) {
  const view = useView();
  const flat = StyleSheet.flatten(style) ?? {};
  const words = Children.toArray(rest.children).filter((one) => typeof one === "string").join("");
  return <Plain {...rest} style={[flat, fitted(flat, view, words)]} />;
}

export function TextInput({ style, ...rest }: TextInputProps) {
  const view = useView();
  const flat = StyleSheet.flatten(style) ?? {};
  return <PlainInput {...rest} style={[flat, fitted(flat, view, rest.value)]} />;
}
