import type { Sendable } from "@hsp/society-client";
import { launchCameraAsync, launchImageLibraryAsync, requestCameraPermissionsAsync } from "expo-image-picker";
import { Platform } from "react-native";

export interface Picked {
  file: Sendable;
  /** Shows it on this device before it is sent. */
  uri: string;
}

// Smaller than the camera makes them, so that they also arrive over a slow connection. It turns the
// photos of an iPhone into JPG, too.
const SIZE = { mediaTypes: "images" as const, quality: 0.6 };

/** From the phone's own picker, which gives the app only what somebody chose. */
export async function choosePhotos(most: number): Promise<Picked[]> {
  const found = await launchImageLibraryAsync({ ...SIZE, allowsMultipleSelection: most > 1, selectionLimit: most });
  return found.canceled ? [] : Promise.all(found.assets.slice(0, most).map(asFile));
}

/** A browser has its own way to the camera, inside its file picker. */
export const HAS_CAMERA = Platform.OS !== "web";

/** Null when the person does not allow it. */
export async function takePhoto(): Promise<Picked[] | null> {
  if (!(await requestCameraPermissionsAsync()).granted) return null;
  const found = await launchCameraAsync(SIZE);
  return found.canceled ? [] : Promise.all(found.assets.map(asFile));
}

async function asFile(asset: { uri: string; file?: File | null; mimeType?: string | null }): Promise<Picked> {
  if (asset.file) return { uri: asset.uri, file: asset.file };
  const content = await (await fetch(asset.uri)).blob();
  const name = (asset.mimeType ?? content.type) === "image/png" ? "photo.png" : "photo.jpg";
  return { uri: asset.uri, file: Object.assign(content, { name }) };
}
