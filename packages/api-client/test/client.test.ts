import { expect, test } from "vitest";

import { createSocietyApi } from "../src/index";

const societyId = "01900000-0000-7000-8000-00000000000a";

function apiAnswering(status: number, body: unknown) {
  const requests: Request[] = [];
  const tokens = ["first", "second"];
  const api = createSocietyApi({
    baseUrl: "https://api.example.test",
    getAccessToken: async () => tokens.shift() ?? null,
    fetch: async (request) => {
      requests.push(request);
      const type = status < 400 ? "application/json" : "application/problem+json";
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
    },
  });
  return { api, requests };
}

test("puts the society in the path and asks for the token each time", async () => {
  const { api, requests } = apiAnswering(200, { items: [], next_cursor: null });
  const list = () =>
    api.GET("/api/v1/societies/{society_id}/audit-records", {
      params: { path: { society_id: societyId }, query: { limit: 10 } },
    });
  const { data } = await list();
  await list();
  expect(data?.items).toEqual([]);
  expect(requests[0]?.url).toBe(
    `https://api.example.test/api/v1/societies/${societyId}/audit-records?limit=10`,
  );
  expect(requests.map((r) => r.headers.get("Authorization"))).toEqual([
    "Bearer first",
    "Bearer second",
  ]);
});

test("returns problem details as a typed error", async () => {
  const { api } = apiAnswering(403, { code: "access.denied", status: 403 });
  const { data, error } = await api.POST("/api/v1/societies/{society_id}/system-checks", {
    params: { path: { society_id: societyId }, header: { "idempotency-key": "key-00000001" } },
  });
  expect(data).toBeUndefined();
  expect(error?.code).toBe("access.denied");
});

test("the contract makes the idempotency key compulsory", () => {
  const { api } = apiAnswering(202, {});
  const path = { society_id: societyId };
  // @ts-expect-error the header is missing
  void (() => api.POST("/api/v1/societies/{society_id}/system-checks", { params: { path } }));
});
