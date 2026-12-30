import { labels } from "./labels";

const ZONE = "Asia/Kolkata";
const instant = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: ZONE });
const day = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: ZONE });
const isoDay = new Intl.DateTimeFormat("en-CA", { timeZone: ZONE });

/** A moment, or a plain date such as "2027-01-15". */
export const formatInstant = (value: string) => instant.format(new Date(value));
export const formatDay = (value: string) =>
  day.format(new Date(value.length === 10 ? `${value}T12:00:00+05:30` : value));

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
  const say = labels.charged;
  const { times, amount, size, measure, total, weight, of_all, quantity, counted, percent, of } = inputs;
  let text: string | null = null;
  if (size && inputs.rate) {
    const byArea = ["carpet", "built_up", "super_built_up", "private"].includes(measure ?? "");
    text = (byArea ? say.area : say.unit)(plain(size), rate(inputs.rate));
  } else if (total && weight && of_all) {
    text = weight === "1" ? say.equal(of_all, rate(total)) : say.weighted(share(weight), share(of_all), rate(total));
  } else if (percent && of) text = say.percent(plain(percent), rate(of));
  else if (quantity && counted) text = say.quantity(plain(quantity), labels.counted[counted] ?? "");
  else if (amount && times && times !== "1") text = rate(amount);
  return text && times && times !== "1" && counted !== "reading" ? say.times(text, times) : text;
}
