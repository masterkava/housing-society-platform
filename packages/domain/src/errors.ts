import type { Problem } from "@hsp/api-client";

/** A refusal of the server, or no answer at all. It holds codes. Each app has its own wording. */
export class ApiError extends Error {
  readonly code: string;
  readonly requestId: string | undefined;
  /** The code of the first problem of each field, by its name in the request body. */
  readonly fields: Record<string, string>;

  constructor(problem?: Partial<Problem>) {
    const code = problem?.code ?? "unknown";
    super(code);
    this.code = code;
    this.requestId = problem?.request_id;
    this.fields = {};
    for (const error of problem?.errors ?? [])
      this.fields[error.field.replace(/^body\./, "")] ??= error.code;
  }
}

/** Turns a refusal into an exception, which is what the query library expects. */
export async function result<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok) throw new ApiError((error ?? {}) as Partial<Problem>);
  return data as T;
}

/** Reports a lost connection the same way as a refusal. */
export const reachable =
  (send: (request: Request) => Promise<Response>) =>
  async (request: Request): Promise<Response> =>
    send(request).catch(() => {
      throw new ApiError({ code: "offline" });
    });

/** A refusal will not change by asking again. A lost connection may. */
export const mayRetry = (count: number, error: Error) =>
  count < 2 && error instanceof ApiError && ["offline", "service.unavailable"].includes(error.code);

export const fieldErrors = (error: Error | null): Record<string, string> =>
  error instanceof ApiError ? error.fields : {};
