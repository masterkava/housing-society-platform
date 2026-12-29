import { facade } from "@hsp/design-tokens";
import { floorOrder } from "@hsp/domain";
import type { ReactNode } from "react";
import { StyleSheet, View } from "react-native";

const STOREYS = 6;
const WINDOWS = 5;

/** The building in the evening, with the light on in one window. A higher floor stands higher. */
export function House({ floor, children }: { floor: string | null; children: ReactNode }) {
  const order = floorOrder(floor);
  const lit = order < 0 ? 0 : Math.min(order, STOREYS - 1);
  return (
    <View style={s.scene}>
      <View aria-hidden style={s.sun} />
      <View aria-hidden style={s.far} />
      <View aria-hidden style={s.wall}>
        {Array.from({ length: STOREYS }, (_, row) => (
          <View key={row} style={s.storey}>
            {Array.from({ length: WINDOWS }, (_, place) => (
              <View key={place} style={[s.window, STOREYS - 1 - row === lit && place === 2 && s.lit]} />
            ))}
          </View>
        ))}
      </View>
      <View style={s.words}>{children}</View>
    </View>
  );
}

const s = StyleSheet.create({
  scene: { minHeight: 216, borderRadius: 14, overflow: "hidden", backgroundColor: facade.sky },
  sun: {
    position: "absolute",
    right: 118,
    top: 22,
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: facade.sun,
  },
  far: { position: "absolute", right: 138, bottom: 0, width: 74, height: 96, backgroundColor: "#d98a63" },
  wall: {
    position: "absolute",
    right: 18,
    bottom: 0,
    width: 138,
    paddingTop: 12,
    paddingHorizontal: 12,
    paddingBottom: 10,
    gap: 9,
    backgroundColor: facade.wall,
    borderTopLeftRadius: 4,
    borderTopRightRadius: 4,
  },
  storey: { flexDirection: "row", justifyContent: "space-between" },
  window: { width: 15, height: 19, borderRadius: 1, backgroundColor: facade.shade },
  lit: { backgroundColor: facade.lit, transform: [{ scale: 1.25 }] },
  words: { flex: 1, padding: 18, paddingRight: 168, justifyContent: "flex-end" },
});
