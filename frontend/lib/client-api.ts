import { API_URL } from "@/lib/api";
import { loginUrl } from "@/lib/login";

export type ApiRequest = { path: string; body?: unknown; method?: "POST" };

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

const NO_ANSWER =
  "We could not reach the server. If you were saving something, check the list before trying again.";

/** Call the backend from the browser. The login cookie is added by the browser itself. */
export async function callApi<T>(
  { path, body, method }: ApiRequest,
  { background = false } = {},
): Promise<T> {
  const post = method === "POST" || body !== undefined;
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method: post ? "POST" : "GET",
      cache: "no-store",
      headers: {
        // Other websites cannot add this header, which protects against CSRF.
        "X-Dashboard-Request": "1",
        // Automatic refreshes do not keep an unused login alive.
        ...(background && { "X-Background-Refresh": "1" }),
        ...(body !== undefined && { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    throw new ApiError("no_answer", NO_ANSWER);
  }
  if (response.status === 204) return undefined as T;
  const answer = await response.json().catch(() => null);
  if (response.ok && answer !== null) return answer as T;
  if (response.status === 401 && answer?.error === "not_logged_in") {
    openFresh(
      loginUrl(path.startsWith("/patient") ? "patient" : "staff", { ended: true }),
    );
  }
  throw new ApiError(answer?.error ?? "no_answer", answer?.message ?? NO_ANSWER);
}

/** Load a whole new page, so that nothing from the previous user stays in memory. */
export function openFresh(path: string) {
  window.location.assign(path);
}

const CHANGED = "appointments-changed";

/** Tell every list on the page to refresh now. */
export function announceChange() {
  window.dispatchEvent(new Event(CHANGED));
}

export function onChange(listener: () => void) {
  window.addEventListener(CHANGED, listener);
  return () => window.removeEventListener(CHANGED, listener);
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : NO_ANSWER;
}
