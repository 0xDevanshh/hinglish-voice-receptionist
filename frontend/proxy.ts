import { type NextRequest, NextResponse } from "next/server";
import { loginUrl } from "@/lib/login";

/**
 * A quick check, so that visitors without a login never see the frame of a private page.
 * It is not the security check: each page asks the backend, and so does every request.
 */
export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const kind = pathname.startsWith("/patient") ? "patient" : "staff";
  const hasCookie =
    request.cookies.has(`${kind}_session`) ||
    request.cookies.has(`__Host-${kind}_session`);
  if (!hasCookie) {
    return NextResponse.redirect(
      new URL(loginUrl(kind, { next: pathname }), request.url),
    );
  }
}

export const config = {
  matcher: ["/dashboard", "/dashboard/:path*", "/patient", "/patient/:path*"],
};
