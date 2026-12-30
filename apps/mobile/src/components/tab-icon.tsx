import { StyleSheet, View } from "react-native";

/** Plain shapes, so that no icon font has to be loaded. */
export function TabIcon({ name, color }: {
  name: "home" | "visitors" | "dues" | "notices" | "society" | "me" | "now" | "helpers" | "expected" | "inside" | "more";
  color: string;
}) {
  const fill = { backgroundColor: color };
  if (name === "home")
    return (
      <View style={[s.house, fill]}>
        {[0, 1, 2, 3].map((place) => (
          <View key={place} style={s.pane} />
        ))}
      </View>
    );
  // An open door.
  if (name === "visitors" || name === "now")
    return (
      <View style={[s.frame, { borderColor: color }]}>
        <View style={[s.door, fill]} />
      </View>
    );
  if (name === "expected")
    return (
      <View style={[s.clock, { borderColor: color }]}>
        <View style={[s.hand, fill]} />
        <View style={[s.hour, fill]} />
      </View>
    );
  if (name === "more")
    return (
      <View style={s.dots}>
        {[0, 1, 2].map((place) => (
          <View key={place} style={[s.dot, fill]} />
        ))}
      </View>
    );
  if (name === "dues")
    return (
      <View style={[s.paper, fill]}>
        {[12, 12, 7].map((width, place) => (
          <View key={place} style={[s.writing, { width }]} />
        ))}
      </View>
    );
  if (name === "notices")
    return (
      <View style={s.board}>
        <View style={[s.pin, fill]} />
        <View style={[s.sheet, fill]}>
          <View style={[s.writing, { width: 14 }]} />
          <View style={[s.writing, { width: 9 }]} />
        </View>
      </View>
    );
  if (name === "society")
    return (
      <View style={s.row}>
        {[14, 20, 14].map((height, place) => (
          <View key={place} style={[s.block, fill, { height }]} />
        ))}
      </View>
    );
  return (
    <View style={s.person}>
      <View style={[s.head, fill]} />
      <View style={[s.body, fill]} />
    </View>
  );
}

const s = StyleSheet.create({
  house: { width: 20, height: 22, borderRadius: 2, padding: 4, gap: 4, flexDirection: "row", flexWrap: "wrap" },
  pane: { width: 4, height: 5, backgroundColor: "#fff" },
  paper: { width: 20, height: 22, borderRadius: 2, padding: 4, gap: 3 },
  writing: { height: 2, backgroundColor: "#fff" },
  board: { alignItems: "center", gap: 1 },
  pin: { width: 6, height: 5, borderRadius: 3 },
  sheet: { width: 22, height: 16, borderRadius: 2, padding: 4, gap: 3 },
  frame: { width: 20, height: 22, borderWidth: 2, borderBottomWidth: 0, alignItems: "flex-start" },
  door: { width: 10, height: 20, borderTopRightRadius: 5 },
  clock: { width: 22, height: 22, borderRadius: 11, borderWidth: 2 },
  hand: { position: "absolute", left: 8, top: 3, width: 2, height: 7 },
  hour: { position: "absolute", left: 8, top: 9, width: 6, height: 2 },
  dots: { flexDirection: "row", alignItems: "center", gap: 4, height: 22 },
  dot: { width: 5, height: 5, borderRadius: 3 },
  row: { flexDirection: "row", alignItems: "flex-end", gap: 2, height: 22 },
  block: { width: 7, borderRadius: 1.5 },
  person: { alignItems: "center", gap: 2 },
  head: { width: 10, height: 10, borderRadius: 5 },
  body: { width: 20, height: 10, borderTopLeftRadius: 10, borderTopRightRadius: 10 },
});
