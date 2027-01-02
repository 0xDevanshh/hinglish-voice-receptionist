export type LoginKind = "patient" | "staff";

/** The call panel on the home page. Opening it never starts a call or the microphone. */
export const CALL_PANEL = "/#call";

const LOGIN_PAGES: Record<LoginKind, string> = {
  patient: "/login",
  staff: "/staff/login",
};

/** The only pages a login may lead to. The first one is the default. */
const PAGES: Record<LoginKind, readonly string[]> = {
  patient: ["/patient"],
  staff: [
    "/dashboard",
    "/dashboard/appointments",
    "/dashboard/doctors",
    "/dashboard/activity",
  ],
};

/** Anything that is not one of our own pages, such as another website, is ignored. */
export function pageAfterLogin(kind: LoginKind, wanted?: unknown) {
  return PAGES[kind].find((page) => page === wanted) ?? PAGES[kind][0];
}

export function loginUrl(
  kind: LoginKind,
  { next, ended }: { next?: string; ended?: boolean } = {},
) {
  const query = new URLSearchParams();
  if (next && next !== PAGES[kind][0]) query.set("next", next);
  if (ended) query.set("ended", "1");
  return query.size > 0 ? `${LOGIN_PAGES[kind]}?${query}` : LOGIN_PAGES[kind];
}
