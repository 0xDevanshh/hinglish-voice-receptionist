import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { connection } from "next/server";
import { cache } from "react";
import { type LoginKind, loginUrl } from "@/lib/login";
import type { PatientUser, PublicHospital, User } from "@/lib/types";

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
export const findUser = cache(() => whoIs<User>("/auth/me"));

/** The logged-in patient, or null. A staff login does not count, and the other way round. */
export const findPatient = cache(() => whoIs<PatientUser>("/patient/auth/me"));

async function whoIs<T>(path: string): Promise<T | null> {
  const response = await ask(path);
  if (response.status === 401) return null;
  if (!response.ok) throw new Error("The backend could not check the login");
  return response.json();
}

/** Use this first in every dashboard page. A layout does not run again for each page. */
export async function requireUser(): Promise<User> {
  const user = await findUser();
  if (!user) redirect(loginUrl("staff"));
  return user;
}

export async function requirePatient(): Promise<PatientUser> {
  const patient = await findPatient();
  if (!patient) redirect(loginUrl("patient"));
  return patient;
}

export async function getFromBackend<T>(
  path: string,
  kind: LoginKind = "staff",
): Promise<T> {
  const response = await ask(path);
  if (response.status === 401) redirect(loginUrl(kind));
  if (!response.ok) throw new Error("The backend could not load this page");
  return response.json();
}

/** For the public pages, which must still open when the backend does not answer. */
export async function getPublicHospitals(): Promise<PublicHospital[] | null> {
  await connection(); // Ask for each visit, not once when building.
  try {
    const response = await fetch(`${BACKEND_URL}/public/hospitals`, {
      cache: "no-store",
      signal: AbortSignal.timeout(20_000),
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}
