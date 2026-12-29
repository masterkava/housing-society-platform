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
