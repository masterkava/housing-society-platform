import type { Schemas } from "@hsp/api-client";
import { formatMoney } from "@hsp/domain";

import { m } from "../../i18n";
import { typedAmount } from "../books/shared";
import { plainPercent } from "./bill";
import type { Head } from "./shared";

export type Price = Schemas["ChargePriceView"];
export type Rule = Schemas["ChargePriceInput"]["rule"];
export type Method = Rule["method"];

export const INLETS = ["water_inlets_15_mm", "water_inlets_20_mm", "water_inlets_25_mm"] as const;
export const AREAS = ["carpet", "built_up", "super_built_up", "private"] as const;

/** A rate can have more decimals than money. */
const rate = (value: string) => (/\.\d{3,}$/.test(plainPercent(value)) ? `₹${plainPercent(value)}` : formatMoney(money(value)));
const money = (value: string) => {
  const [whole, cents] = plainPercent(value).split(".");
  return cents ? `${whole}.${cents.padEnd(2, "0")}` : whole!;
};

/** The price of a charge in one sentence. */
export function inWords({ rule, per }: Pick<Price, "rule" | "per">, heads: Head[]): string {
  const say = m.charges.words;
  const time = m.charges.perShort[per];
  switch (rule.method) {
    case "fixed":
      return say.each(rate(rule.amount), time);
    case "shared": {
      const [first, ...more] = rule.weights;
      const how = !first ? "equal" : first.measure.startsWith("water") ? "inlets" : more.length ? "weighted" : first.measure;
      return say.shared(rate(rule.total), time, say.hows[how] ?? say.hows.weighted!);
    }
    case "area":
      return say.area(rate(rule.rate), m.measurement[rule.measure].toLowerCase(), time);
    case "quantity":
      return rule.bands.length > 1
        ? say.steps
        : say.quantity(rate(rule.bands[0]!.rate), m.charges.counteds[rule.counted].toLowerCase(), time);
    case "percentage": {
      const of = heads.find((head) => head.id === rule.of_head_id)?.name ?? m.charges.constructionCost.toLowerCase();
      return say.percentage(plainPercent(rule.percent), of) + (rule.of_head_id ? "" : ` ${time}`);
    }
    case "listed":
      return say.listed(rule.amounts.length, time);
  }
}

/** Who pays it, unless everybody does. */
export function onlyWhom({ applies_to }: Pick<Price, "applies_to">): string | null {
  const { whom, only } = m.charges.words;
  const found = [
    applies_to.occupancy && whom[applies_to.occupancy],
    applies_to.only_with_lift && whom.lift,
    applies_to.node_ids.length > 0 && whom.buildings,
    applies_to.unit_kinds.length > 0 && whom.kinds,
  ].filter(Boolean);
  return found.length ? only(found.join(", ")) : null;
}

/** Reads "A-101 1500", "A-101, 1,500" or two columns of a spreadsheet, one flat on each line. */
export function readList(text: string, flats: Map<string, string>) {
  const amounts: { unit_id: string; amount: string }[] = [];
  const wrong: string[] = [];
  for (const line of text.split("\n").map((one) => one.trim()).filter(Boolean)) {
    const [, label = "", amount = ""] = /^(.+?)[\s,;:]+₹?\s*([\d,]+(?:\.\d{1,2})?)$/.exec(line) ?? [];
    const unit_id = flats.get(label.toLowerCase());
    if (unit_id) amounts.push({ unit_id, amount: typedAmount(amount) });
    else wrong.push(line);
  }
  return { amounts, wrong };
}
