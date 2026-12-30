import { cleanup } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, vi } from "vitest";

import { changeView } from "../src/services/view";

afterEach(cleanup);
afterEach(() => {
  changeView({ language: "en", large: false });
  localStorage.clear();
});

export const went: unknown[] = [];
afterEach(() => void went.splice(0));

// The navigation of the phone. The tests look at one screen, and at where it wants to go.
vi.mock("expo-router", () => {
  const go = (to: unknown) => void went.push(to);
  const router = { navigate: go, replace: go, back: () => go("back"), canGoBack: () => true };
  return { useRouter: () => router, useFocusEffect: useEffect };
});

/** What the phone's own picker gives when it is opened. */
export const photosToPick: { uri: string; file: File }[] = [];
vi.mock("expo-image-picker", () => ({
  launchImageLibraryAsync: async () => ({ canceled: photosToPick.length === 0, assets: photosToPick.splice(0) }),
  launchCameraAsync: async () => ({ canceled: true, assets: null }),
  requestCameraPermissionsAsync: async () => ({ granted: false }),
}));
