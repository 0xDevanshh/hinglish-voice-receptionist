import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import type { User } from "@/lib/types";

const BACKEND_URL = process.env.BACKEND_URL || "http://localhost:8000";

/** Ask the backend as the current user. Never cached, because the answer is private. */
async function ask(path: string) {
  const cookie = (await cookies()).toString();
  return fetch(`${BACKEND_URL}${path}`, {
    headers: { cookie },
    cache: "no-store",
    signal: AbortSignal.timeout(20_000),
  });
}

/**
 * The logged-in user, or null. React's cache only shares the answer between parts of the
 * same page for the same request, never between users.
 */
export const findUser = cache(async (): Promise<User | null> => {
  const response = await ask("/auth/me");
  if (response.status === 401) return null;
  if (!response.ok) throw new Error("The backend could not check the login");
  return response.json();
});

/** Use this first in every dashboard page. A layout does not run again for each page. */
export async function requireUser(): Promise<User> {
  const user = await findUser();
  if (!user) redirect("/login");
  return user;
}

export async function getFromBackend<T>(path: string): Promise<T> {
  const response = await ask(path);
  if (response.status === 401) redirect("/login");
  if (!response.ok) throw new Error("The backend could not load this page");
  return response.json();
}
