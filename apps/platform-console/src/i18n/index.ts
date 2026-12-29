import { en } from "./en";

export const m = en;

const instant = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Asia/Kolkata",
});
const day = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" });

export const formatInstant = (value: string) => instant.format(new Date(value));
export const formatDay = (value: string) => day.format(new Date(value));
