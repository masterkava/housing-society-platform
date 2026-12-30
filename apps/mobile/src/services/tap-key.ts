import { useRef } from "react";

/** Tells the server that a second tap means the same visitor. It is not a secret, and phones have no
 * `crypto.randomUUID`. */
const newKey = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;

/** The same key for as long as the same thing is sent. */
export function useTapKey() {
  const last = useRef({ sent: "", key: "" });
  return (body: unknown) => {
    const sent = JSON.stringify(body);
    if (last.current.sent !== sent) last.current = { sent, key: newKey() };
    return last.current.key;
  };
}
