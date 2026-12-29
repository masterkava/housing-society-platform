import { Platform } from "react-native";

/** Where the API answers. A release build must name it, and only with encryption. */
export function apiAddress(configured = process.env.EXPO_PUBLIC_API_URL, development = __DEV__): string {
  if (configured?.startsWith("https://") || (configured && development)) return configured.replace(/\/$/, "");
  if (Platform.OS === "web") return location.origin;
  if (development) return "http://localhost:8000";
  throw new Error("EXPO_PUBLIC_API_URL must be an https address");
}
