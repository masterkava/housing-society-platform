import { colours, radius } from "@hsp/design-tokens";
import { type Photos, usePhotos } from "@hsp/society-client";
import { useState } from "react";
import { Image, Linking, Pressable, StyleSheet, View } from "react-native";

import { Button, FieldError, LinkButton, Notice, Strong } from "../../components/ui";
import { m } from "../../i18n";
import { choosePhotos, HAS_CAMERA, type Picked, takePhoto } from "../../services/pick-photos";

/** The photos of one form, with what shows them on this device. */
export function usePicked() {
  const photos = usePhotos();
  const [seen, setSeen] = useState(new Map<unknown, string>());
  const add = (more: Picked[]) => {
    setSeen((now) => new Map([...now, ...more.map((one) => [one.file, one.uri] as const)]));
    photos.add(more.map((one) => one.file));
  };
  return { photos, seen, add };
}

export function PhotoPicker({ picked, error }: { picked: ReturnType<typeof usePicked>; error?: string | undefined }) {
  const { photos, seen, add } = picked;
  const [refused, setRefused] = useState(false);
  const take = async () => {
    const taken = await takePhoto();
    setRefused(!taken);
    if (taken) add(taken);
  };
  return (
    <View style={s.field}>
      <Strong>{m.complaints.photos}</Strong>
      <Chosen photos={photos} seen={seen} />
      {error && <FieldError code={error} />}
      {refused && <Notice tone="warn">{m.complaints.noCamera}</Notice>}
      {photos.room > 0 && HAS_CAMERA && <Button title={m.complaints.camera} onPress={() => void take()} />}
      {photos.room > 0 && (
        <Button title={m.complaints.choose} onPress={() => void choosePhotos(photos.room).then(add)} />
      )}
    </View>
  );
}

const Chosen = ({ photos, seen }: { photos: Photos; seen: Map<unknown, string> }) => (
  <View style={s.row}>
    {photos.chosen.map((file, place) => (
      <View key={seen.get(file) ?? place} style={s.chosen}>
        <Image source={{ uri: seen.get(file) ?? "" }} style={s.photo} alt={m.complaints.photo(place + 1)} />
        <LinkButton
          title={m.common.remove}
          label={m.complaints.removePhoto(place + 1)}
          onPress={() => photos.remove(file)}
        />
      </View>
    ))}
  </View>
);

/** Photos that were sent. A touch opens one in full. */
export function PhotoRow({ photos, urls }: { photos: { id: string }[]; urls: Map<string, string> }) {
  if (photos.length === 0) return null;
  return (
    <View style={s.row}>
      {photos.map((photo, place) => {
        const url = urls.get(photo.id);
        return (
          url && (
            <Pressable
              key={photo.id}
              role="link"
              aria-label={m.complaints.photo(place + 1)}
              onPress={() => void Linking.openURL(url)}
            >
              <Image source={{ uri: url }} style={s.photo} alt="" />
            </Pressable>
          )
        );
      })}
    </View>
  );
}

const s = StyleSheet.create({
  field: { marginTop: 14 },
  row: { flexDirection: "row", flexWrap: "wrap", gap: 10, marginTop: 8 },
  chosen: { alignItems: "flex-start" },
  photo: { width: 104, height: 80, borderRadius: radius.control, backgroundColor: colours.ground },
});
