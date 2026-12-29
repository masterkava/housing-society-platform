import { expect, test } from "vitest";

import { SocietySession, type TokenStore } from "../src/index";

const signedIn = (refresh_token: string) => ({
  user_id: "u",
  session_id: "s",
  access_token: "access",
  access_token_expires_in: 900,
  refresh_token,
});

function phone(kept: string | null, answer: (body: { refresh_token?: string }) => Response | Promise<Response>) {
  const written: (string | null)[] = [];
  const store: TokenStore = {
    read: async () => kept,
    write: async (token) => {
      kept = token;
      written.push(token);
    },
  };
  const sent: { refresh_token?: string }[] = [];
  const session = new SocietySession({
    baseUrl: "https://society.example",
    store,
    send: async (request) => {
      sent.push((await request.json()) as { refresh_token?: string });
      return answer(sent.at(-1)!);
    },
  });
  return { session, written, sent };
}

test("a phone continues its session with the kept token, and keeps the new one", async () => {
  const { session, sent, written } = phone("first", () => Response.json(signedIn("second")));
  await session.resume();
  expect([session.state(), await session.token()]).toEqual(["in", "access"]);
  expect([sent, written]).toEqual([[{ refresh_token: "first" }], ["second"]]);
});

test("a phone without a kept token asks nobody and is signed out", async () => {
  const { session, sent } = phone(null, () => Response.error());
  await session.resume();
  expect([session.state(), sent]).toEqual(["out", []]);
});

test("a phone without a connection stays signed in and keeps its token", async () => {
  const { session, written } = phone("first", () => Promise.reject(new Error("no connection")));
  await session.resume();
  expect([session.state(), await session.token(), written]).toEqual(["in", null, []]);
});

test("a refused token is thrown away", async () => {
  const { session, written } = phone("old", () => Response.json({ code: "auth.session_ended" }, { status: 401 }));
  await session.resume();
  expect([session.state(), written]).toEqual(["out", [null]]);
});

test("signing out ends the session on the server and forgets the token", async () => {
  const { session, sent, written } = phone("first", () => new Response(null, { status: 204 }));
  await session.signOut();
  expect([session.state(), sent, written]).toEqual(["out", [{ refresh_token: "first" }], [null]]);
});
