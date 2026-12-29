import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(cleanup);

export const went: unknown[] = [];
afterEach(() => void went.splice(0));

// The navigation of the phone. The tests look at one screen, and at where it wants to go.
vi.mock("expo-router", () => {
  const go = (to: unknown) => void went.push(to);
  const router = { navigate: go, replace: go, back: () => go("back"), canGoBack: () => true };
  return { useRouter: () => router };
});
