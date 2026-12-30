import { locale, onSpeak, said } from "./speech";

const ZONE = "Asia/Kolkata";
const inIndia = () => {
  const format = (parts: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat(locale, { ...parts, timeZone: ZONE, numberingSystem: "latn" });
  return {
    instant: format({ dateStyle: "medium", timeStyle: "short" }),
    day: format({ dateStyle: "medium" }),
    time: format({ timeStyle: "short" }),
    weekday: format({ weekday: "short" }),
  };
};
let shown = inIndia();
onSpeak(() => {
  shown = inIndia();
});
const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: ZONE });

/** A moment, or a plain date such as "2027-01-15". */
export const formatInstant = (value: string) => shown.instant.format(new Date(value));
export const formatDay = (value: string) =>
  shown.day.format(new Date(value.length === 10 ? `${value}T12:00:00+05:30` : value));

export const formatTime = (value: string) => shown.time.format(new Date(value));

/** How a day is called near today. Further away it is a date. */
export function nearDay(value: string, now = new Date()): string {
  const that = today(new Date(value));
  if (that === today(now)) return said.near.today;
  if (that === today(new Date(now.getTime() + 86_400_000))) return said.near.tomorrow;
  if (that === today(new Date(now.getTime() - 86_400_000))) return said.near.yesterday;
  return formatDay(that);
}

/** The time alone today, and with the day before or after it. */
export const formatNear = (value: string, now = new Date()) =>
  today(new Date(value)) === today(now) ? formatTime(value) : `${nearDay(value, now)}, ${formatTime(value)}`;

/** Monday to Sunday, as short as the language allows. */
export const weekdays = () =>
  // The first of March 2027 is a Monday.
  Array.from({ length: 7 }, (_, place) => shown.weekday.format(new Date(Date.UTC(2027, 2, 1 + place, 12))));

/** How many days of the week lie before the first of this month, and how many days it has. */
export function monthShape(month: string): { before: number; days: number } {
  const [year, number] = month.split("-").map(Number) as [number, number];
  return {
    before: (new Date(Date.UTC(year, number - 1, 1)).getUTCDay() + 6) % 7,
    days: new Date(Date.UTC(year, number, 0)).getUTCDate(),
  };
}

/** The date in India at that moment, in the form that the API and date fields use. */
export const today = (now = new Date()) => isoDay.format(now);

// It works on the text, because money is never a floating-point number.
function grouped(amount: string) {
  const [, sign = "", whole = "0", cents = "00"] = /^(-?)(\d+)(?:\.(\d{2}))?$/.exec(amount) ?? [];
  return { sign, whole: whole.replace(/(\d)(?=(\d\d)+\d$)/g, "$1,"), cents };
}

/** ₹ with Indian grouping. */
export function formatMoney(amount: string): string {
  const { sign, whole, cents } = grouped(amount);
  return `${sign}₹${whole}${cents === "00" ? "" : `.${cents}`}`;
}

/** For a column of figures: always with two decimals, so that they stand below each other. */
export function formatAmount(amount: string): string {
  const { sign, whole, cents } = grouped(amount);
  return `${sign}${whole}.${cents}`;
}

export const isNothing = (amount: string) => /^-?0+(\.0+)?$/.test(amount);

/** "240 KB" or "3.2 MB". */
export const formatSize = (bytes: number) =>
  bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${(bytes / 1_000_000).toFixed(1).replace(".0", "")} MB`;

/** "PDF, 240 KB" */
export const fileFacts = (file: { content_type: string; size: number }) =>
  [said.fileKind[file.content_type], formatSize(file.size)].filter(Boolean).join(", ");

const FLOORS: Record<string, number> = { ground: 0, g: 0, stilt: 0, lower: -1, basement: -1 };

/** Where a floor stands in the building. Floors are free text, so "Ground" and "12th" both count. */
export function floorOrder(label: string | null): number {
  if (!label) return -99;
  const number = /-?\d+/.exec(label);
  if (number) return Number(number[0]) * (/^b/i.test(label) ? -1 : 1);
  return FLOORS[label.trim().toLowerCase().split(/\s+/)[0]!] ?? -98;
}

const plain = (value: string) => (value.includes(".") ? value.replace(/\.?0+$/, "") : value);
/** A rate can have more than two decimals. */
const rate = (value: string) => (/\.\d{3,}$/.test(plain(value)) ? `₹${plain(value)}` : formatMoney(value.replace(/^(\d+\.\d)$/, "$10").replace(/(\.\d\d)0+$/, "$1")));

/** Weights are areas or counts, not money. The server writes them as whole numbers or fractions. */
const share = (value: string) => {
  const [parts, of] = value.split("/");
  return of ? plain((Number(parts) / Number(of)).toFixed(2)) : value;
};

/** How the amount of a charge came about, from what the server kept with the bill. */
export function howCharged(inputs: Record<string, string | null>): string | null {
  const say = said.charged;
  const { times, amount, size, measure, total, weight, of_all, quantity, counted, percent, of } = inputs;
  let text: string | null = null;
  if (size && inputs.rate) {
    const byArea = ["carpet", "built_up", "super_built_up", "private"].includes(measure ?? "");
    text = (byArea ? say.area : say.unit)(plain(size), rate(inputs.rate));
  } else if (total && weight && of_all) {
    text = weight === "1" ? say.equal(of_all, rate(total)) : say.weighted(share(weight), share(of_all), rate(total));
  } else if (percent && of) text = say.percent(plain(percent), rate(of));
  else if (quantity && counted) text = say.quantity(plain(quantity), said.counted[counted] ?? "");
  else if (amount && times && times !== "1") text = rate(amount);
  return text && times && times !== "1" && counted !== "reading" ? say.times(text, times) : text;
}

/** The first day of the month that is `ahead` months after the one of `day`. */
export function monthAfter(day: string, ahead: number): string {
  const count = Number(day.slice(0, 4)) * 12 + Number(day.slice(5, 7)) - 1 + ahead;
  return `${Math.floor(count / 12)}-${String((count % 12) + 1).padStart(2, "0")}-01`;
}

/** "October 2026", or "October to December 2026". */
export function spanName(starts_on: string, months = 1): string {
  const last = monthAfter(starts_on, months - 1);
  const name = (day: string) => said.months[Number(day.slice(5, 7)) - 1]!;
  const year = (day: string) => day.slice(0, 4);
  if (months === 1) return said.span.one(name(starts_on), year(starts_on));
  if (year(starts_on) === year(last)) return said.span.sameYear(name(starts_on), name(last), year(last));
  return said.span.twoYears(name(starts_on), year(starts_on), name(last), year(last));
}

/** How many months lie between the first and the last day of a bill. */
export const monthsOf = (first: string, last: string) =>
  (Number(last.slice(0, 4)) - Number(first.slice(0, 4))) * 12 + Number(last.slice(5, 7)) - Number(first.slice(5, 7)) + 1;
