import { type NextRequest, NextResponse } from "next/server";

/**
 * A quick check, so that visitors without a login never see the dashboard's frame.
 * It is not the security check: each page asks the backend, and so does every request.
 */
export function proxy(request: NextRequest) {
  const hasCookie =
    request.cookies.has("staff_session") ||
    request.cookies.has("__Host-staff_session");
  if (!hasCookie) return NextResponse.redirect(new URL("/login", request.url));
}

export const config = { matcher: ["/dashboard", "/dashboard/:path*"] };
