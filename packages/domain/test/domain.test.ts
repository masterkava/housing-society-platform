import { expect, test } from "vitest";

import { ApiError, floorOrder, formatAmount, formatDay, formatMoney, isNothing, result, today } from "../src";

test("money is grouped the Indian way without ever becoming a number", () => {
  expect(["0.00", "999.00", "1000.50", "100000.00", "-12345678.00", "90071992547409931.25"].map(formatMoney)).toEqual([
    "₹0", "₹999", "₹1,000.50", "₹1,00,000", "-₹1,23,45,678", "₹90,07,19,92,54,74,09,931.25",
  ]);
});

test("figures in a column keep their two decimals", () => {
  expect(["0.00", "-100000.00", "1000.50"].map(formatAmount)).toEqual(["0.00", "-1,00,000.00", "1,000.50"]);
  expect(["0", "0.00", "-0.00", "0.01", "10.00"].map(isNothing)).toEqual([true, true, true, false, false]);
});

test("days are those of India", () => {
  expect(today(new Date("2027-01-15T18:30:00Z"))).toBe("2027-01-16");
  expect(formatDay("2027-01-15")).toBe("15 Jan 2027");
  expect(formatDay("2027-01-15T20:00:00Z")).toBe("16 Jan 2027");
});

test("floors stand above each other", () => {
  const floors = ["2", "Ground", "10th", "B1", "1", "B2", null, "Podium"];
  expect([...floors].sort((a, b) => floorOrder(b) - floorOrder(a))).toEqual([
    "10th", "2", "1", "Ground", "B1", "B2", "Podium", null,
  ]);
});

test("a refusal keeps its codes", async () => {
  const problem = {
    code: "request.invalid",
    request_id: "ref-1",
    errors: [
      { field: "body.name", code: "string_too_short", message: "" },
      { field: "body.name", code: "other", message: "" },
    ],
  };
  const refused = result(Promise.resolve({ error: problem, response: new Response(null, { status: 422 }) }));
  await expect(refused).rejects.toMatchObject({
    code: "request.invalid", requestId: "ref-1", fields: { name: "string_too_short" },
  });
  await expect(refused).rejects.toBeInstanceOf(ApiError);
  const empty = result(Promise.resolve({ response: new Response(null, { status: 204 }) }));
  await expect(empty).resolves.toBeUndefined();
});
